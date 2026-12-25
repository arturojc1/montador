"""La pestaña Fotos: elegir una no rehace las demás tarjetas ni mueve lo que se está viendo."""
import json
import os
import re
import shutil
import subprocess
import unittest

WEB = os.path.join(os.path.dirname(__file__), "..", "montador", "estudio_web")

ARNES = r"""
class Caja { constructor() { this.h = []; this.puestas = 0; }
  get children() { return this.h; }
  get firstElementChild() { return this.h[0] || null; }
  insertBefore(e, sitio) { if (e.caja) e.remove(); const k = sitio ? this.h.indexOf(sitio) : this.h.length; this.h.splice(k, 0, e); e.caja = this; this.puestas++; } }
class El { constructor(n) { this.n = n; this.caja = null; }
  get nextElementSibling() { return this.caja.h[this.caja.h.indexOf(this) + 1] || null; }
  remove() { if (this.caja) this.caja.h.splice(this.caja.h.indexOf(this), 1); this.caja = null; } }
const T = Object.fromEntries([..."abcdef"].map(n => [n, new El(n)])), c = new Caja(), res = [];
for (const orden of ["abcde", "abde", "abde", "fabde", "edbaf", ""]) {
  c.puestas = 0; ponerTarjetas(c, [...orden].map(n => T[n]));
  res.push([c.h.map(e => e.n).join(""), c.puestas]);
}
let y = 500, desplazado = 0, alto = 0;
const st = { pestana: "fotos" }, window = { innerHeight: 900, scrollBy: (_, d) => { desplazado += d; } };
const $ = s => ({ getBoundingClientRect: () => ({ top: s === "#fot-libres" ? y + alto : 100 }) });
sinSalto(() => { alto = 243; }); const baja = desplazado;
desplazado = 0; st.pestana = "musica"; sinSalto(() => { alto = 0; });
console.log(JSON.stringify({ res, baja, otra: desplazado }));
"""


@unittest.skipUnless(shutil.which("node"), "hace falta node")
class TestTarjetas(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(os.path.join(WEB, "estudio.js"), encoding="utf-8") as f:
            js = f.read()
        fns = "\n".join(re.search(rf"^function {n}\(.*?^}}", js, re.S | re.M).group(0) for n in ("sinSalto", "ponerTarjetas"))
        r = subprocess.run(["node", "-e", fns + ARNES], capture_output=True, text=True)
        if r.returncode:
            raise AssertionError(r.stderr)
        cls.r = json.loads(r.stdout)

    def test_solo_se_tocan_las_que_cambian(self):
        self.assertEqual([x[0] for x in self.r["res"]], ["abcde", "abde", "abde", "fabde", "edbaf", ""])
        self.assertEqual([x[1] for x in self.r["res"]][:4], [5, 0, 0, 1])

    def test_lo_que_se_ve_no_se_mueve(self):
        self.assertEqual((self.r["baja"], self.r["otra"]), (243, 0))


if __name__ == "__main__":
    unittest.main()
