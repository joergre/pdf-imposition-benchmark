import importlib.util
from pathlib import Path
import unittest

MODULE_PATH = Path(__file__).parents[1] / "scripts" / "check_repo_hygiene.py"
spec = importlib.util.spec_from_file_location("check_repo_hygiene", MODULE_PATH)
hygiene = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hygiene)


class HygieneTextTests(unittest.TestCase):
    def test_clean_public_record_is_accepted(self):
        text = '{"werk_id":"Meder_1978_Gesetz","quell_pdf_sha256":"abc"}\n'
        self.assertEqual(hygiene.find_text_violations("ground_truth/x.jsonl", text), [])

    def test_private_host_path_ip_token_and_pdf_are_rejected(self):
        samples = {
            "host": "https://" + "meder" + ".reuter.sc/x",
            "alias": "meder" + "-vps",
            "other_host": "bs" + "nextgen",
            "srv": "/srv/meder" + "-korpus/x",
            "home": "/home/" + "joerg/file.pdf",
            "ip4": "192.168." + "1.4",
            "token": "ghp_" + "a" * 36,
        }
        for label, text in samples.items():
            with self.subTest(label=label):
                self.assertTrue(hygiene.find_text_violations("bad.md", text))

    def test_pdf_suffix_is_rejected(self):
        self.assertTrue(hygiene.find_path_violations("assets/example.pdf", 100))


if __name__ == "__main__":
    unittest.main()
