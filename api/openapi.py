"""API sxemasini chiqaradi: python -m api.openapi > webapp/openapi.json"""

import json

from api.app import create_app

if __name__ == "__main__":
    print(json.dumps(create_app().openapi(), ensure_ascii=False, indent=1))
