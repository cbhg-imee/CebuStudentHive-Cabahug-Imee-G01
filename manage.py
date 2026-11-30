#!/usr/bin/env python
import os
import sys


def main():
    if sys.argv[1:2] == ["test"]:
        # Override an inherited application settings module before Django starts.
        os.environ["DJANGO_SETTINGS_MODULE"] = "cebustudenthive.settings_test"
    else:
        os.environ.setdefault("DJANGO_SETTINGS_MODULE", "cebustudenthive.settings")
    from django.core.management import execute_from_command_line
    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
