import argparse
import json
from pathlib import Path

from .desk.contracts import ACTIONS


def configure():
    parser = argparse.ArgumentParser(description='Prepare PCM command spools for a paired actuator rig')
    parser.add_argument('--journal', default='cuespool.json')
    sub = parser.add_subparsers(dest='action', required=True)
    for action in ACTIONS:
        cmd = sub.add_parser(action)
        cmd.add_argument('request', nargs='?', default='{}', help='JSON object or @file')
        if action in ('emit', 'fetch'):
            cmd.add_argument('--out', type=Path)
    decoder = sub.add_parser('decode', help='decode a controller WAV without its journal')
    decoder.add_argument('file', type=Path)
    decoder.add_argument('--start', type=int, default=0)
    decoder.add_argument('--stop', type=int)
    difference = sub.add_parser('file-diff', help='compare two spool WAV files')
    difference.add_argument('before', type=Path)
    difference.add_argument('after', type=Path)
    host = sub.add_parser('serve')
    host.add_argument('--host', default='127.0.0.1')
    host.add_argument('--port', type=int, default=8080)
    sub.add_parser('demo')
    sub.add_parser('bench').add_argument('--size', type=int, default=256)
    replay = sub.add_parser('fault-replay')
    replay.add_argument('--size', type=int, default=12)
    replay.add_argument('--seed', type=int, default=47)
    return parser


def execute(args):
    if args.action == 'decode':
        from .media.service import preview_file

        return preview_file(args.file, args.start, args.stop)
    if args.action == 'file-diff':
        from .media.service import compare_files

        return compare_files(args.before, args.after)
    if args.action in ('demo', 'bench', 'fault-replay'):
        from .gateway.service import bench, demo, replay

        if args.action == 'demo':
            return demo()
        if args.action == 'bench':
            return bench(args.size)
        return replay(args.size, args.seed)
    from .journal.service import Journal

    journal = Journal(args.journal)
    if args.action == 'serve':
        from .gateway.http import serve

        serve(journal, args.host, args.port)
        return None
    from .gateway.http import perform

    raw = args.request
    if raw.startswith('@'):
        raw = Path(raw[1:]).read_text(encoding='utf-8')
    reply = perform(journal, args.action, json.loads(raw))
    if getattr(args, 'out', None):
        from .media.service import export, verify_receipt

        _, blob = verify_receipt(reply)
        export(blob, args.out)
    return reply


def main():
    parser = configure()
    try:
        response = execute(parser.parse_args())
    except (ValueError, OSError) as exc:
        parser.exit(2, f'{exc}\n')
    if response is not None:
        print(json.dumps(response, ensure_ascii=False))


if __name__ == '__main__':
    main()
