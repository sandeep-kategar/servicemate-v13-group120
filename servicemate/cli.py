"""Chat interface.   python -m servicemate.cli --member M1 --date 2026-12-07 --trace"""
import argparse
import datetime
from pathlib import Path

from .agent import Agent
from .db import connect
from .llm import OllamaLLM
from .logger import Logger


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--member", default="M1", help="M1 and M2 share flat A101; M3 and M4 are other flats")
    p.add_argument("--date", default=datetime.date.today().isoformat(), help="session date YYYY-MM-DD")
    p.add_argument("--db", default="data/society.db")
    p.add_argument("--log", default="logs/chat.jsonl")
    p.add_argument("--model", default="qwen2.5:3b")
    p.add_argument("--mode", default="react", choices=["react", "baseline"])
    p.add_argument("--trace", action="store_true", help="show each step with its tokens")
    a = p.parse_args()
    Path(a.db).parent.mkdir(parents=True, exist_ok=True)
    con, log = connect(a.db), Logger(a.log, "chat")

    def start(member):
        agent = Agent(con, log, OllamaLLM(log, a.model), member, a.date, mode=a.mode)
        print(f"ServiceMate [{a.model}] - {agent.name}, household {agent.account}, session date {a.date}")
        print("Commands: /switch M2, /state, /quit")
        if agent.resume_notice():
            print("Bot:", agent.resume_notice())
        return agent

    agent = start(a.member)
    while True:
        try:
            text = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not text:
            continue
        if text == "/quit":
            break
        if text == "/state":
            print(agent.state)
            continue
        if text.startswith("/switch"):
            try:
                agent = start(text.split()[1].upper())
            except (IndexError, ValueError):
                print("Usage: /switch M2")
            continue
        print("Bot:", agent.handle(text))
        if a.trace:
            for s in agent.last["steps"]:
                print("   ", s)


if __name__ == "__main__":
    main()
