"""Refresh due squad purchase plans; run from a server scheduler."""

from app.squad_agent import run_due_plans


def main() -> None:
    due, succeeded = run_due_plans()
    print(f"구매 계획 점검: 대상 {due}건, 성공 {succeeded}건")
    if succeeded != due:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
