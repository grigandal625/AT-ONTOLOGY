import logging
import os
import sys

import django
import dotenv

from at_ontology.core.arguments import ARGS_TO_ENV_MAPPING
from at_ontology.core.arguments import get_args
from at_ontology.core.arguments import get_call_command_index
from at_ontology.utils.settings import get_django_settings_module

dotenv.load_dotenv(".env")

logger = logging.getLogger(__name__)

call_command_index = get_call_command_index()
if call_command_index is not None:
    args = get_args(sys.argv[1:call_command_index])
else:
    args = get_args()
for arg_name, arg_value in args.items():
    env_arg_name = ARGS_TO_ENV_MAPPING.get(arg_name)
    if env_arg_name and arg_value is not None:
        os.environ[env_arg_name] = str(arg_value)

settings_module = get_django_settings_module()

os.environ.setdefault("DJANGO_SETTINGS_MODULE", settings_module)
django.setup()
