"""Lo que la página pregunta (en su propio cuadro, no en uno del sistema) y el botón que ajusta la música desde Escenas y Fotos."""
import json
import os
import re
import shutil
import subprocess
import unittest

WEB = os.path.join(os.path.dirname(__file__), "..", "montador", "estudio_web")

ARNES = r"""
const els = {}, res = {}, pedidos = [], hechos = [];
const nuevo = () => ({ hidden: false, disabled: false, textContent: "", title: "", className: "", classList: { add() {} } });
const $ = s => els[s] || (els[s] = nuevo());
const preguntas = [], confirm = t => { preguntas.push(t); return true; };
const oyentes = [];
$("#consulta").addEventListener = (_, f) => oyentes.push(f);
$("#consulta").showModal = function () { this.open = true; };
const cerrar = v => { const d = $("#consulta"); d.returnValue = v; d.open = false; oyentes.splice(0).forEach(f => f()); };

const st = { seqNav: 1 }, vigente = n => n === st.seqNav, seg = x => `${x} s`, plural = (n, a, b) => `${n} ${n === 1 ? a : b}`, largoDe = t => t.d;
let hay = true; const hayTramo = () => hay, pintarTomas = () => {};
const E = { sid: "d1", datos: { inicio_s: 0, fin_s: 20 }, trozos: [{ estado: "elegido" }] }, P = { sid: "f", datos: { compases_tramo: 9, compas_s: 2 }, fotos: [1, 2, 3], cpf: 2 };
const vaciarGuardados = async p => hechos.push(`guarda ${p}`), cargarProyecto = async () => false, pintarSelectorSegmentos = () => {};
const cargarFotos = async s => hechos.push(`fotos ${s}`), cargarEscenas = async s => hechos.push(`escenas ${s}`);
const lista = (e, xs) => hechos.push(xs), mensajesEscenas = (mal, avisos) => hechos.push([mal, avisos]), errores = d => d.errores;
let respuesta = { status: 200, d: {} };
const pedirSeguro = async (m, r, c) => { pedidos.push(c); return respuesta; };
(async () => {
  let p = consultar("¿Marcar?", "Marcar"); res.texto = [$("#consulta-texto").textContent, $("#consulta-si").textContent, $("#consulta").open];
  cerrar("si"); res.si = await p;
  p = consultar("a", "b"); cerrar("no"); res.no = await p;
  p = consultar("a", "b"); cerrar(""); res.escape = await p;
  res.nativo = preguntas.length;

  const v = (falta_s, sobra_s, extra) => { pintarContador({ tomas: [], falta_s, sobra_s, ...extra }); return $("#esc-ajustar").hidden; };
  res.contador = [v(3, 0), v(0, 2), v(0, 0), v(3, 0, { errores: ["x"] })];
  hay = false; res.contador.push(v(3, 0)); hay = true;
  const f = (n, c) => { P.fotos = Array(n).fill(0); P.datos.compases_tramo = c; pintarContadorFotos(); return $("#fot-ajustar").hidden; };
  res.fotos = [f(3, 5), f(3, 8), f(3, 9), f(4, 5), f(0, 9)];

  await ajustarMusicaDe("escenas"); res.escenas = hechos.splice(0);
  respuesta = { status: 200, d: { avisos: ["Puede notarse"] } }; await ajustarMusicaDe("fotos"); res.aviso = hechos.splice(0);
  respuesta = { status: 400, d: { errores: ["no"] } }; await ajustarMusicaDe("escenas"); res.error = hechos.splice(0);
  res.pedidos = pedidos; res.libre = $("#esc-ajustar").disabled;
  const L = { jugando: true, pintado: 1000, PINTAR_MS: 28, xDelante: { tipo: "video", ini: 0, fin: 4 } }; globalThis.L = L;
  const s = (ahora, t, cambios = {}) => { const antes = { ...L }; Object.assign(L, cambios); const r = sobraPintar(ahora, t); for (const k in cambios) L[k] = antes[k]; return r; };
  res.pintar = [s(1016, 2), s(1033, 2), s(1016, 3.97), s(1016, 5)];
  res.siempre = [{ jugando: false }, { forzar: true }, { cambio: {} }, { adelanto: {} }, { relevo: {} }, { espera: {} }, { arranque: {} }, { bucle: true }, { xDelante: null },
    { xDelante: { tipo: "foto", ini: 0, fin: 4 } }].map(c => s(1016, 2, c));
  console.log(JSON.stringify(res));
})();
"""


@unittest.skipUnless(shutil.which("node"), "hace falta node")
class TestConsultas(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(os.path.join(WEB, "estudio.js"), encoding="utf-8") as f:
            cls.js = f.read()
        fns = "\n".join(re.search(rf"^(async )?function {n}\(.*?^}}|^function {n}\(.*}}$", cls.js, re.S | re.M).group(0)
                        for n in ("consultar", "pintarContador", "ajustarMusicaDe", "pintarContadorFotos", "sobraPintar"))
        fns += "\n" + re.search(r"^function cabenFotos\(.*$", cls.js, re.M).group(0)
        r = subprocess.run(["node", "-e", fns + ARNES], capture_output=True, text=True)
        if r.returncode:
            raise AssertionError(r.stderr)
        cls.r = json.loads(r.stdout)

    def test_pregunta_en_su_cuadro(self):
        r = self.r
        self.assertEqual(r["texto"], ["¿Marcar?", "Marcar", True])
        self.assertEqual((r["si"], r["no"], r["escape"], r["nativo"]), (True, False, False, 0))

    def test_no_quedan_cuadros_del_sistema(self):
        self.assertEqual(len(re.findall(r"(?<![\w.])confirm\(", self.js)), 1)          # el de reserva, dentro de consultar

    def test_el_boton_sale_si_no_cuadra(self):
        self.assertEqual(self.r["contador"], [False, False, True, True, True])
        self.assertEqual(self.r["fotos"], [True, True, False, False, True])

    def test_sonando_se_repinta_uno_de_cada_dos(self):
        """Lejos de los cortes; cerca, o con algo a medias, todos."""
        self.assertEqual(self.r["pintar"], [True, False, False, False])
        self.assertEqual(self.r["siempre"], [False] * 10)

    def test_ajusta_y_recarga(self):
        r = self.r
        self.assertEqual(r["escenas"], ["guarda escenas", "escenas d1"])
        self.assertEqual(r["aviso"], ["guarda fotos", "fotos f", [], ["Puede notarse"]])
        self.assertEqual(r["error"], ["guarda escenas", [["no"], []]])
        self.assertEqual(r["pedidos"], [{"accion": "musica", "sid": s, "cambios": {"duracion_s": "clips"}} for s in ("d1", "f", "d1")])
        self.assertFalse(r["libre"])


if __name__ == "__main__":
    unittest.main()
