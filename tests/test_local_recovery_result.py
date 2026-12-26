import json
import unittest


class LocalRecoveryResultTests(unittest.TestCase):
    def test_local_result_passed_rto_and_rpo(self) -> None:
        with open("observability/local-recovery-result.json", encoding="utf-8") as file:
            result = json.load(file)

        self.assertEqual(result["final_ready_replicas"], 2)
        self.assertEqual(result["failed_requests"], 0)
        self.assertEqual(result["actual_rpo"], 0)
        self.assertLessEqual(result["actual_rto"], result["target_rto"])
        self.assertEqual(result["result"], "passed")


if __name__ == "__main__":
    unittest.main()
