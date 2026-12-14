"""Backward-compatible entry point for the independent-role LLM tests."""
import unittest
if __name__=='__main__':
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromName('test_llm_roles'))
    raise SystemExit(0 if result.wasSuccessful() else 1)
