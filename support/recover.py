"""Finish half-done requests: python -m support.recover"""
from .api import build_workflow

if __name__ == "__main__":
    for item in build_workflow().recover():
        print(item["id"], item["was"], "->", item["now"])
