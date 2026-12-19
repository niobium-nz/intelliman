"""IM-111 (#17). One authorized TEST storage run or read-only inspection on an Apple Silicon Mac."""
import sys

import check_edge_signin as host


def main(args, stream):
    try:
        if not args or args[0] != "TEST":
            raise ValueError()
        run, allowed = host.storage.request(args[1:])
    except ValueError:
        print("STOP - expected TEST verify and digest, or TEST inspect, digest and run ID.", file=sys.stderr)
        return 2

    return host.main(["TEST", "storage", args[2]], stream, probe=(args[1], run, allowed))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], sys.stdin.buffer))
