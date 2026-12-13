"""Local entry point for a single Modal chat session."""

import argparse
import re
import signal
import sys


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        prog="./run.sh",
        description="Chat with a Hugging Face model on an ephemeral Modal GPU.",
        epilog="Example: ./run.sh --model munekazu/Huihui-Qwen3.8-27B-abliterated-FP8",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--model", required=True, help="Hugging Face model ID")
    parser.add_argument("--gpu", default="H100", help="Single Modal GPU type")
    parser.add_argument("--system-prompt", help="Initial system message")
    parser.add_argument("--context-length", type=int, default=16384, help="Context window in tokens")
    parser.add_argument("--max-tokens", type=int, default=4096, help="Output token budget per turn")
    parser.add_argument("--temperature", type=float, default=1.0, help="Sampling temperature (0 to 2)")
    parser.add_argument("--top-p", type=float, default=1.0, help="Nucleus sampling probability (0 < p <= 1)")
    for flag in ("frequency", "presence"):
        parser.add_argument(f"--{flag}-penalty", type=float, default=0.0, help=f"{flag.title()} penalty (-2 to 2)")
    args = parser.parse_args(argv)
    if not re.fullmatch(r"[\w.-]+(?:/[\w.-]+)?", args.model) or any(
        part.startswith((".", "-")) or part.endswith((".", "-")) or ".." in part or "--" in part
        for part in args.model.split("/")
    ):
        parser.error("--model must be a Hugging Face model ID")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", args.gpu):
        parser.error("--gpu must name one GPU type")
    if not 0 < args.max_tokens < args.context_length:
        parser.error("--max-tokens must be positive and smaller than --context-length")
    if not 0 <= args.temperature <= 2 or not 0 < args.top_p <= 1:
        parser.error("temperature must be in [0, 2] and top-p in (0, 1]")
    if not all(-2 <= value <= 2 for value in (args.frequency_penalty, args.presence_penalty)):
        parser.error("penalties must be in [-2, 2]")
    return args


def chat(args, stream):
    history = []
    if args.system_prompt:
        history.append({"role": "system", "content": args.system_prompt})
    sampling = {key: getattr(args, key) for key in
                ("temperature", "top_p", "frequency_penalty", "presence_penalty", "max_tokens")}
    while True:
        try:
            prompt = input("You> ").strip()
        except EOFError:
            print()
            return
        if prompt == "/exit":
            return
        if not prompt:
            continue
        turn = [*history, {"role": "user", "content": prompt}]
        reply = []
        print("Assistant> ", end="", flush=True)
        for kind, value in stream(turn, sampling):
            if kind == "context_error":
                print(f"\n{value}", file=sys.stderr)
                break
            print(value, end="", flush=True)
            reply.append(value)
        else:
            history = [*turn, {"role": "assistant", "content": "".join(reply)}]
        print()


def main():
    args = parse_args()
    try:
        import modal
    except ModuleNotFoundError as error:
        if error.name != "modal":
            raise
        sys.exit("Install the Modal client with: python3 -m pip install -r requirements.txt")
    from worker import create_app

    def stop(signum, frame):
        raise SystemExit(128 + signum)

    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, stop)
    try:
        app, worker = create_app(args)
        with modal.enable_output(), app.run():
            print(f"Modal app {app.app_id} | Loading {args.model} on {args.gpu}", flush=True)
            engine = worker()
            engine.ready.remote()
            print("Ready. Type /exit or press Ctrl-D to close.")
            chat(args, engine.reply.remote_gen)
    except KeyboardInterrupt:
        print("\nSession interrupted.", file=sys.stderr)
        return 130
    except Exception as error:
        print(f"Chat failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
