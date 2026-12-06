#!/bin/sh
# «bin/montador» de las pruebas de motor.rs: cada prueba lo enlaza (symlink) en su carpeta y deja sus opciones para
# motor_falso.py en <carpeta>/opciones. Un enlace y no un guion escrito en cada prueba: ejecutar un fichero recién
# escrito mientras otra prueba lanza procesos puede dar «Text file busy» (ETXTBSY).
set -eu
falso="$(dirname "$(readlink -f "$0")")/motor_falso.py"
opciones="$(cat "$(dirname "$0")/../opciones")"
eval "set -- $opciones \"\$@\""
exec python3 -u "$falso" "$@"
