"""Creates the notes table in DynamoDB Local, for compose. Terraform owns the real table, so this refuses to run
unless APP_DYNAMODB_ENDPOINT_URL points somewhere, and never in production."""

import sys
import time

import boto3
from botocore.exceptions import ClientError, EndpointConnectionError

from app.notes.storage import create_table
from app.settings import Settings


def main(settings: Settings | None = None, attempts: int = 30, wait: float = 1.0) -> int:
    settings = settings or Settings()
    if settings.dynamodb_endpoint_url is None or settings.is_production:
        print("Only for DynamoDB Local: set APP_DYNAMODB_ENDPOINT_URL outside production.", file=sys.stderr)
        return 2
    resource = boto3.resource("dynamodb", endpoint_url=str(settings.dynamodb_endpoint_url))
    # DynamoDB Local takes a few seconds to start, and compose can't tell when it's ready.
    for _ in range(attempts):
        try:
            create_table(resource, settings.table_name)
        except EndpointConnectionError:
            time.sleep(wait)
            continue
        except ClientError as error:
            if error.response.get("Error", {}).get("Code") != "ResourceInUseException":
                raise
            print(f"Table {settings.table_name} already exists.")
            return 0
        print(f"Created table {settings.table_name}.")
        return 0
    print(f"DynamoDB Local didn't answer after {attempts} tries.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
