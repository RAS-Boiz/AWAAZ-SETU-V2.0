"""Print a new CITIZEN_DATA_KEY: `python -m core_api.modules.citizens.keygen`."""

from core_api.modules.citizens.service import new_key

if __name__ == "__main__":
    print(new_key())
