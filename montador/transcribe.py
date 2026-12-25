"""El proceso que transcribe con Cohere Transcribe. Lo lanza `voces.py` con el Python que tenga PyTorch y Transformers
(el de Montador no los lleva): `python -I transcribe.py <modelo>`. No importa nada del paquete.

Habla por líneas JSON. Al cargar escribe {"listo": "cuda" | "cpu"} o {"error": "…"}. Después, por cada {"ruta", "idioma"}
que lee, contesta {"palabras": [{"inicio_s", "fin_s", "palabra", "prob"}]} o {"error": "…"}. Acaba al cerrarse su entrada.

Usa la tarjeta gráfica si le cabe y, si no, el procesador. Solo usa el modelo de la caché local: no descarga nada.
"""
import json
import os
import subprocess
import sys

HZ = 16000
VENTANA_S = (20, 28)        # cada trozo se corta en el punto más silencioso entre estos segundos
GPU_LIBRE_MB = 1300         # el modelo en float16 y su trabajo
RAM_LIBRE_MB = 4500         # el modelo en float32


def leer_audio(ruta):
    """El audio en mono, 16 kHz y float32 de −1 a 1. Lo lee ffmpeg."""
    import numpy as np
    r = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", ruta, "-vn", "-ac", "1", "-ar", str(HZ),
                        "-f", "s16le", "-"], capture_output=True)
    if r.returncode:
        lineas = [x for x in r.stderr.decode("utf-8", "replace").splitlines() if x.strip()]
        raise RuntimeError("ffmpeg no pudo extraer el audio" + (f" ({lineas[-1].strip()})" if lineas else ""))
    return np.frombuffer(r.stdout, np.int16).astype(np.float32) / 32768


def ventanas(audio):
    """[(inicio, fin)] en muestras: trozos de 28 s como mucho, cortados donde menos suena para no partir palabras."""
    import numpy as np
    res, a, paso = [], 0, HZ // 10
    while len(audio) - a > VENTANA_S[1] * HZ:
        zona = audio[a + VENTANA_S[0] * HZ:a + VENTANA_S[1] * HZ]
        energia = (zona.reshape(-1, paso) ** 2).mean(axis=1)
        b = a + VENTANA_S[0] * HZ + int(np.argmin(energia)) * paso + paso // 2
        res.append((a, b))
        a = b
    return res + ([(a, len(audio))] if len(audio) > a else [])


def con_probabilidad(marcas, piezas, media):
    """[{"text", "timestamp"}] con la confianza de cada palabra. `piezas`: [(texto de la ficha, probabilidad)], donde
    «▁» abre palabra. Las marcas pueden saltarse palabras (un signo suelto); la que no se encuentre lleva la media."""
    palabras = []
    for texto, prob in piezas:
        if texto.startswith("▁") or not palabras:
            palabras.append([texto.lstrip("▁"), [prob]])
        else:
            palabras[-1][0] += texto
            palabras[-1][1].append(prob)
    res, desde = [], 0
    for m in marcas:
        prob = media
        for j in range(desde, min(desde + 4, len(palabras))):
            if palabras[j][0] == m["text"].strip():
                prob, desde = sum(palabras[j][1]) / len(palabras[j][1]), j + 1
                break
        res.append(dict(m, prob=prob))
    return res


def ram_libre_mb():
    try:
        with open("/proc/meminfo", encoding="ascii") as f:
            return next(int(x.split()[1]) // 1024 for x in f if x.startswith("MemAvailable:"))
    except (OSError, StopIteration):
        return None


def sin_tarjeta(e):
    """Si el error es que otro programa tiene ocupada la tarjeta. No siempre llega como OutOfMemoryError: las bibliotecas de NVIDIA dan el suyo."""
    return any(x in str(e) for x in ("out of memory", "ALLOC_FAILED", "CUDA error"))


class Transcribe:
    def __init__(self, modelo):
        import torch
        from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor
        self.torch, self.clase, self.nombre, self.modelo = torch, AutoModelForSpeechSeq2Seq, modelo, None
        torch.set_num_threads(max(1, (os.cpu_count() or 2) * 3 // 4))     # que se pueda seguir usando el PC
        self.proc = AutoProcessor.from_pretrained(modelo, local_files_only=True)
        if torch.cuda.is_available() and torch.cuda.mem_get_info()[0] / 2 ** 20 >= GPU_LIBRE_MB:
            try:
                return self._cargar("cuda")
            except RuntimeError as e:
                if not sin_tarjeta(e):
                    raise
        self._al_procesador()

    def _cargar(self, donde):
        self.modelo = self.clase.from_pretrained(
            self.nombre, dtype=self.torch.float16 if donde == "cuda" else self.torch.float32, local_files_only=True,
            use_kernels=False).to(donde).eval()
        self.donde = donde

    def _al_procesador(self):
        self.modelo = None
        if self.torch.cuda.is_available():
            self.torch.cuda.empty_cache()
        libre = ram_libre_mb()
        if libre is not None and libre < RAM_LIBRE_MB:
            raise MemoryError(f"no hay memoria para transcribir: hacen falta unos {RAM_LIBRE_MB / 1000:.1f} GB libres y "
                              f"quedan {libre / 1000:.1f}. Cierra algún programa y repite")
        self._cargar("cpu")

    def transcribir(self, ruta, idioma):
        audio, res = leer_audio(ruta), []
        for a, b in ventanas(audio):
            trozo = audio[a:b]
            if len(trozo) < HZ // 10 or not trozo.any():
                continue
            try:
                marcas = self._una(trozo, idioma)
            except RuntimeError as e:
                if self.donde != "cuda" or not sin_tarjeta(e):
                    raise
                marcas = None                                # se sigue con el procesador
            if marcas is None:
                self._al_procesador()
                marcas = self._una(trozo, idioma)
            for m in marcas:
                ini, fin = m["timestamp"]
                res.append({"inicio_s": round(a / HZ + ini, 2), "fin_s": round(a / HZ + fin, 2),
                            "palabra": m["text"].strip(), "prob": round(m["prob"], 3)})
        return res

    def _una(self, audio, idioma):
        ent = self.proc.apply_transcription_request(audio, language=idioma, processor_kwargs={"sampling_rate": HZ})
        ent = ent.to(self.modelo.device, dtype=self.modelo.dtype)
        with self.torch.inference_mode():
            sal = self.modelo.generate(**ent, return_alignment_logits=True, output_scores=True)
        indice = ent.get("audio_chunk_index")
        texto = self.proc.decode(sal.sequences, skip_special_tokens=True, audio_chunk_index=indice)
        if not any(t.strip() for t in texto):
            return []
        marcas = self.proc.align_word_timestamps(texto, sal.alignment_logits, ent["attention_mask"], language=idioma,
                                                 audio_chunk_index=indice)[0]["chunks"]
        fichas = sal.sequences[0][-len(sal.scores):].tolist()
        especiales = set(self.proc.tokenizer.all_special_ids)
        piezas = [(t, float(s[0].float().softmax(-1)[f])) for f, t, s in
                  zip(fichas, self.proc.tokenizer.convert_ids_to_tokens(fichas), sal.scores) if f not in especiales]
        media = sum(p for _, p in piezas) / len(piezas) if piezas else 0.0
        return con_probabilidad([m for m in marcas if m["text"].strip() and None not in m["timestamp"]], piezas, media)


def principal():
    salida = os.fdopen(os.dup(1), "w", encoding="utf-8")     # lo que impriman las bibliotecas va a stderr
    os.dup2(2, 1)

    def decir(x):
        salida.write(json.dumps(x, ensure_ascii=False) + "\n")
        salida.flush()

    try:
        motor = Transcribe(sys.argv[1])
    except ImportError as err:
        return decir({"error": f"a este Python le falta {err.name or 'PyTorch o Transformers'} ({sys.executable})"})
    except Exception as err:
        return decir({"error": str(err) if isinstance(err, MemoryError) else f"{type(err).__name__}: {err}"})
    decir({"listo": motor.donde})
    for linea in sys.stdin:
        pedido = json.loads(linea)
        try:
            decir({"palabras": motor.transcribir(pedido["ruta"], pedido["idioma"])})
        except Exception as err:
            decir({"error": str(err) if type(err) in (RuntimeError, MemoryError) else f"{type(err).__name__}: {err}"})


if __name__ == "__main__":
    principal()
