"""Cohérence du projet : les fichiers et les noms suivent-ils dans toutes les constructions ?"""
import re
import shutil
import subprocess
import unittest

from support import ROOT


def read(name):
    return (ROOT / name).read_text("utf-8")


class Project(unittest.TestCase):
    scripts = sorted(p.name for p in ROOT.glob("*.js"))

    def test_scripts_are_bundled(self):
        for name in self.scripts:
            self.assertIn(f'src="/{name}"', read("index.html"))
            self.assertIn(f'"{name}"', read("build_desktop.py"), name)
            self.assertIn(f'"{name}"', read("desktop.py"), name)

    def test_workflow_matches_build(self):
        workflow = read(".github/workflows/build.yml")
        program = re.search(r'"--name", "([\w-]+)", "--noconfirm", \*drivers', read("build_desktop.py"))[1]
        self.assertIn(f"dist/{program} --check", workflow)
        copy = next(line for line in workflow.splitlines() if line.strip().startswith("cp "))
        for path in ROOT.glob("*.py"):
            if path.name not in ("build_desktop.py", "desktop.py"):
                self.assertIn(path.name, copy, "à ajouter à la copie VS Code")
        for name in self.scripts:
            self.assertTrue(name in copy or (name.startswith("lot") and "lot*.js" in copy), name)

    def test_icons_exist(self):
        for name in ("icons/icon.ico", "icons/icon.icns", "vscode/icon.png"):
            self.assertTrue((ROOT / name).is_file(), name)

    @unittest.skipUnless(shutil.which("node"), "node absent")
    def test_javascript_syntax(self):
        inline = re.search(r"<script>(.*?)</script>", read("index.html"), re.S)[1]
        sources = [inline] + [read(n) for n in self.scripts]
        for source in [*sources, "\n".join(sources), read("vscode/extension.js")]:
            done = subprocess.run(["node", "--check", "-"], input=source, text=True, capture_output=True,
                                  encoding="utf-8")
            self.assertEqual(done.returncode, 0, done.stderr)


if __name__ == "__main__":
    unittest.main()
