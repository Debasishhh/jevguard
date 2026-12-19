"""CLI: jevguard [--cascade] "<prompt>" """

import argparse
import json

from dotenv import load_dotenv


def main() -> None:
    load_dotenv()
    parser = argparse.ArgumentParser(
        prog="jevguard",
        description="Screen a prompt. Exit code 0 = allow, 1 = flag or block.",
    )
    parser.add_argument("prompt", nargs="+", help="prompt text")
    parser.add_argument(
        "--cascade",
        action="store_true",
        help="screen with a local classifier first; call Jev only when it is unsure "
        "(needs: pip install 'jevguard-llm[local]')",
    )
    args = parser.parse_args()
    prompt = " ".join(args.prompt)

    if args.cascade:
        from .cascade import check_cascade

        result = check_cascade(prompt)
    else:
        from .guard import check

        result = check(prompt)
    print(json.dumps(result.to_dict(), indent=2))
    raise SystemExit(0 if result.verdict.value == "allow" else 1)


if __name__ == "__main__":
    main()
