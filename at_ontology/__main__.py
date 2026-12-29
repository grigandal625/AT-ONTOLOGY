import asyncio
import logging
import os
import sys
from typing import Tuple

from at_queue.core.session import ConnectionParameters
from django.core import management
from django.core.asgi import get_asgi_application
from uvicorn import Config
from uvicorn import Server

from at_ontology.absolute.django_init import args
from at_ontology.absolute.django_init import get_args
from at_ontology.core.arguments import get_call_command_index
from at_ontology.core.component import ATOntology

logger = logging.getLogger(__name__)

CONNECTION_KEYS = ("url", "host", "port", "login", "password", "virtualhost", "ssl")

django_application = get_asgi_application()


def run_call_command(argv: list[str]) -> int:
    if not argv:
        print(
            "Usage: python -m at_ontology call_command <command> [args...]",
            file=sys.stderr,
        )
        return 2

    command_name, *command_args = argv
    commands = management.get_commands()
    if command_name not in commands:
        print(f"Unknown command: {command_name!r}", file=sys.stderr)
        return 1

    command = management.load_command_class(commands[command_name], command_name)
    command._called_from_command_line = True
    parser = command.create_parser("python -m at_ontology call_command", command_name)
    options = vars(parser.parse_args(command_args))
    positional_args = []
    for action in parser._actions:
        if action.option_strings:
            continue
        value = options.pop(action.dest, None)
        if value is None:
            continue
        if isinstance(value, (list, tuple)):
            positional_args.extend(value)
        else:
            positional_args.append(value)
    try:
        management.call_command(command, *positional_args, **options)
    except management.base.SystemCheckError as exc:
        if options.get("traceback"):
            raise
        print(str(exc), file=sys.stderr)
        return getattr(exc, "returncode", 1)
    except management.base.CommandError as exc:
        if options.get("traceback"):
            raise
        print(f"{exc.__class__.__name__}: {exc}", file=sys.stderr)
        return getattr(exc, "returncode", 1)
    return 0


def get_component(args: dict = None) -> Tuple[ATOntology, dict]:
    args = dict(args or get_args())
    connection_parameters = ConnectionParameters(
        **{key: args[key] for key in CONNECTION_KEYS if key in args}
    )

    try:
        if not os.path.exists("/var/run/at_ontology/"):
            os.makedirs("/var/run/at_ontology/")

        with open("/var/run/at_ontology/pidfile.pid", "w") as f:
            f.write(str(os.getpid()))
    except PermissionError:
        pass

    return ATOntology(connection_parameters), args


async def main_with_django(args: dict = None):
    component, args = get_component(args=args)
    server_host = args.pop("server_host", "localhost")
    server_port = args.pop("server_port", 8000)
    component_task: asyncio.Task | None = None

    async def app(scope, receive, send):
        nonlocal component_task
        if scope["type"] == "lifespan":
            while True:
                message = await receive()
                if message["type"] == "lifespan.startup":
                    try:
                        logging.basicConfig(level=logging.INFO)
                        await component.initialize()
                        await component.register()
                        component_task = asyncio.create_task(component.start())
                    except Exception as exc:
                        await send({"type": "lifespan.startup.failed", "message": str(exc)})
                        return
                    await send({"type": "lifespan.startup.complete"})
                elif message["type"] == "lifespan.shutdown":
                    if component_task is not None:
                        component_task.cancel()
                        try:
                            await component_task
                        except asyncio.CancelledError:
                            pass
                    await send({"type": "lifespan.shutdown.complete"})
                    break
        else:
            scope["components"] = {"ATOntology": component}
            await django_application(scope, receive, send)

    config = Config(
        app=app,
        host=server_host,
        port=server_port,
        lifespan="on",
    )
    server = Server(config=config)
    await server.serve()


if __name__ == "__main__":
    call_command_index = get_call_command_index()
    if call_command_index is not None:
        sys.exit(run_call_command(sys.argv[call_command_index + 1:]))

    management.call_command("migrate")
    try:
        management.call_command("createsuperuser", "--no-input")
    except management.base.CommandError:
        pass
    from at_ontology.model_definitions import load_standard_models_if_missing

    load_standard_models_if_missing()
    asyncio.run(main_with_django(args=args))
