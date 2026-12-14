from typing import TYPE_CHECKING

import boto3

from app.settings import Settings

if TYPE_CHECKING:
    from mypy_boto3_dynamodb.service_resource import DynamoDBServiceResource, Table


def notes_table(settings: Settings) -> "Table":
    endpoint = str(settings.dynamodb_endpoint_url) if settings.dynamodb_endpoint_url else None
    resource: DynamoDBServiceResource = boto3.resource("dynamodb", endpoint_url=endpoint)
    return resource.Table(settings.table_name)


def create_table(resource: "DynamoDBServiceResource", name: str) -> "Table":
    """For tests and DynamoDB Local only. Terraform makes the real table, with the same keys and capacity."""
    table = resource.create_table(
        TableName=name,
        KeySchema=[{"AttributeName": "owner", "KeyType": "HASH"}, {"AttributeName": "note_id", "KeyType": "RANGE"}],
        AttributeDefinitions=[
            {"AttributeName": "owner", "AttributeType": "S"},
            {"AttributeName": "note_id", "AttributeType": "S"},
        ],
        # Inside the always-free tier; on-demand isn't (ARCHITECTURE decision 2).
        ProvisionedThroughput={"ReadCapacityUnits": 5, "WriteCapacityUnits": 5},
    )
    table.wait_until_exists()
    return table
