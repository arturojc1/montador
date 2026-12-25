#!/usr/bin/env bash
# Ejecutor del banco de fluidez: abre la APP de escritorio sobre el proyecto de banco con el modo banco activo, deja que la
# página mida cada nivel, muestrea desde fuera la CPU y la memoria de sus procesos y, al acabar, escribe el informe.
# Hace falta la sesión gráfica de Arturo: la app abre una ventana unos 10 minutos por pasada. Por eso no arranca sin --si.
# Ver tools/banco/LEEME.md.
set -euo pipefail

AQUI="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
RAIZ="$(cd "$AQUI/../.." && pwd)"
PY="${MONTADOR_PYTHON:-python3}"

uso() {
  cat <<'FIN'
Uso: tools/banco/ejecutar.sh PROYECTO_BANCO --si [opciones]

  PROYECTO_BANCO   carpeta generada con «montador banco crear» (proyecto.json con banco: true)
  --si             confirma que se puede abrir la ventana de la app (se tarda ~10 minutos por pasada)
  --sin-limite     solo la pasada sin límite de CPU (por defecto: una con límite de portátil modesto y otra sin límite)
  --solo-limite    solo la pasada con límite
  --cpu N          el límite de la pasada limitada, en % de un núcleo (por defecto 200: dos núcleos)
  --solo N0,N5     solo esos niveles
  --calidad ligera calidad de la vista previa (por defecto normal)
  --max S          mide como mucho S segundos por nivel (para probar el ejecutor sin esperar 60 s por nivel)
  --mas k=v        otro parámetro para la página, para comparar (p. ej. pintar=0: la Línea se repinta en todos los fotogramas de la pantalla)
  --timeout S      tiempo máximo de cada pasada (por defecto 1500 s)
  --salida F.md    dónde escribir el informe (por defecto docs/investigacion/AAAA-MM-DD-banco-de-fluidez.md)
  --sin-informe    no escribe el informe
  --web            no abre la app: arranca el estudio web y dice qué URL abrir en un navegador (sin CPU ni límite)

La app es la de esta rama (la instalada lleva el modo banco desde la 0.7.0): MONTADOR_APP=<binario> la fija; si no, se usa
app/src-tauri/target/release/montador-app o .../debug/montador-app. MONTADOR_PYTHON fija el Python (motor e informe).
FIN
}

BANCO=""; SI=0; LIMITADA=1; ILIMITADA=1; CPU=200; SOLO=""; CALIDAD=""; MAX=""; MAS=""; TIMEOUT=1500; SALIDA=""; INFORME=1; WEB=0
while [ $# -gt 0 ]; do
  case "$1" in
    -h|--help) uso; exit 0 ;;
    --si) SI=1 ;;
    --sin-limite) LIMITADA=0 ;;
    --solo-limite) ILIMITADA=0 ;;
    --cpu) CPU="${2:?falta el valor de --cpu}"; shift ;;
    --solo) SOLO="${2:?falta el valor de --solo}"; shift ;;
    --calidad) CALIDAD="${2:?falta el valor de --calidad}"; shift ;;
    --max) MAX="${2:?falta el valor de --max}"; shift ;;
    --mas) MAS="&${2:?falta el valor de --mas}"; shift ;;
    --timeout) TIMEOUT="${2:?falta el valor de --timeout}"; shift ;;
    --salida) SALIDA="${2:?falta el valor de --salida}"; shift ;;
    --sin-informe) INFORME=0 ;;
    --web) WEB=1 ;;
    -*) echo "ejecutar.sh: opción desconocida: $1" >&2; uso >&2; exit 2 ;;
    *) if [ -z "$BANCO" ]; then BANCO="$1"; else echo "ejecutar.sh: sobra «$1»" >&2; exit 2; fi ;;
  esac
  shift
done
[ -n "$BANCO" ] || { uso >&2; exit 2; }
if [ "$LIMITADA" = 0 ] && [ "$ILIMITADA" = 0 ]; then echo "ejecutar.sh: --sin-limite y --solo-limite a la vez no dejan ninguna pasada" >&2; exit 2; fi
if [ "$SI" != 1 ]; then
  echo "ejecutar.sh: esto abre la ventana de la app durante ~10 minutos por pasada y usa la CPU a fondo. Avisa a Arturo y repite con --si." >&2
  exit 2
fi

BANCO="$(cd "$BANCO" 2>/dev/null && pwd)" || { echo "ejecutar.sh: no existe la carpeta del banco" >&2; exit 1; }
"$PY" - "$BANCO" <<'PYFIN' || { echo "ejecutar.sh: $BANCO no es un banco de fluidez (falta «banco: true» en proyecto.json): genéralo con «montador banco crear»" >&2; exit 1; }
import json, sys
p = json.load(open(sys.argv[1] + "/proyecto.json", encoding="utf-8"))
sys.exit(0 if p.get("banco") is True else 1)
PYFIN
RES="$BANCO/.cache/banco"
mkdir -p "$RES"

# --- la app de esta rama
APP=""
if [ "$WEB" = 0 ]; then
  if [ -n "${MONTADOR_APP:-}" ]; then APP="$MONTADOR_APP"
  else
    for c in "$RAIZ/app/src-tauri/target/release/montador-app" "$RAIZ/app/src-tauri/target/debug/montador-app"; do
      if [ -x "$c" ]; then APP="$c"; break; fi
    done
  fi
  if [ -z "$APP" ] || [ ! -x "$APP" ]; then
    echo "ejecutar.sh: no hay una app de esta rama. Compílala (desde app/: cargo tauri build --no-bundle) o fija MONTADOR_APP=<binario>." >&2
    echo "             (La instalada lo lleva desde la 0.7.0: MONTADOR_APP=/usr/bin/montador-app.)" >&2
    exit 1
  fi
fi

PID_APP=""; PID_MUESTREO=""
parar_pid() {   # parar_pid PID: TERM, espera hasta 10 s y KILL (por PID, nunca por patrón)
  local p="$1" i
  [ -n "$p" ] || return 0
  kill -TERM "$p" 2>/dev/null || return 0
  for i in $(seq 1 50); do kill -0 "$p" 2>/dev/null || break; sleep 0.2; done
  kill -0 "$p" 2>/dev/null && kill -KILL "$p" 2>/dev/null || true
  wait "$p" 2>/dev/null || true
}
limpiar() { parar_pid "$PID_MUESTREO"; parar_pid "$PID_APP"; }
trap limpiar EXIT
trap 'echo "ejecutar.sh: interrumpido" >&2; exit 130' INT TERM

CORRIDAS=()
FALLO=0

pasada() {   # pasada ETIQUETA CPU(0 = sin límite)
  local etq="$1" cpu="$2" corrida params fin espera=0 limite
  corrida="$(date +%Y%m%d-%H%M%S)-$etq"
  params="banco=1&corrida=$corrida&etiqueta=$etq"
  [ -z "$SOLO" ] || params+="&solo=$SOLO"
  [ -z "$CALIDAD" ] || params+="&calidad=$CALIDAD"
  [ -z "$MAX" ] || params+="&max=$MAX"
  params+="$MAS"
  fin="$RES/$corrida-fin.json"
  if [ "$cpu" = 0 ]; then limite="sin límite"; else limite="CPUQuota=${cpu}%"; fi
  echo "== Pasada «$etq» ($limite), corrida $corrida"
  if [ "$WEB" = 1 ]; then
    local puerto="${BANCO_PUERTO:-8799}"
    "$RAIZ/bin/montador" estudio --proyecto "$BANCO" --puerto "$puerto" >/dev/null 2>&1 &
    PID_APP=$!
    echo "   Estudio web en marcha. Abre en un navegador: http://127.0.0.1:$puerto/?$params"
    echo "   (la CPU no se muestrea y no hay límite en este modo)"
  else
    if [ "$cpu" = 0 ]; then
      env MONTADOR_PROYECTO="$BANCO" MONTADOR_RAIZ="$RAIZ" MONTADOR_BANCO="$params" "$APP" >/dev/null 2>&1 &
    else
      env MONTADOR_PROYECTO="$BANCO" MONTADOR_RAIZ="$RAIZ" MONTADOR_BANCO="$params" \
        systemd-run --user --scope -q -p "CPUQuota=${cpu}%" "$APP" >/dev/null 2>&1 &
    fi
    PID_APP=$!
    "$PY" "$AQUI/muestrear.py" --pid "$PID_APP" --salida "$RES/sistema-$corrida.json" --corrida "$corrida" \
      --etiqueta "$etq" --limite "$limite" &
    PID_MUESTREO=$!
  fi
  CORRIDAS+=("$corrida")
  while [ ! -f "$fin" ]; do
    if ! kill -0 "$PID_APP" 2>/dev/null; then echo "   la app terminó antes de acabar el banco" >&2; FALLO=1; break; fi
    if [ "$espera" -ge "$TIMEOUT" ]; then echo "   agotado el tiempo ($TIMEOUT s)" >&2; FALLO=1; break; fi
    sleep 2; espera=$((espera + 2))
  done
  parar_pid "$PID_MUESTREO"; PID_MUESTREO=""
  parar_pid "$PID_APP"; PID_APP=""
  [ -f "$fin" ] && echo "   hecha en ~${espera} s"
  return 0
}

if [ "$LIMITADA" = 1 ] && [ "$WEB" = 0 ]; then pasada "cpu${CPU}" "$CPU"; fi
if [ "$ILIMITADA" = 1 ]; then
  pasada "sin_limite" 0
fi

if [ "$INFORME" = 1 ] && [ "${#CORRIDAS[@]}" -gt 0 ]; then
  ARGS=("$BANCO"); for c in "${CORRIDAS[@]}"; do ARGS+=(--corrida "$c"); done
  [ -z "$SALIDA" ] || ARGS+=(--salida "$SALIDA")
  "$PY" "$AQUI/informe.py" "${ARGS[@]}" || FALLO=1
fi
exit "$FALLO"
