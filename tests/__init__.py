"""Las pruebas no leen ni tocan la biblioteca de verdad (las LUT y los aspectos del usuario): cada tanda tiene la suya, vacía."""
import atexit
import os
import shutil
import tempfile

if "MONTADOR_BIBLIOTECA" not in os.environ:
    os.environ["MONTADOR_BIBLIOTECA"] = tempfile.mkdtemp(prefix="montador-biblioteca-")
    atexit.register(shutil.rmtree, os.environ["MONTADOR_BIBLIOTECA"], True)
