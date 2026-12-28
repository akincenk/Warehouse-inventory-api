import csv
from io import StringIO

import pytest

from app.db.session import Base, engine

INVENTORY_FIELDS = [
    "id", "sku_id", "sku_code", "sku_name", "supplier_id", "supplier_name",
    "on_hand", "reorder_point", "reorder_qty",
]
ORDER_FIELDS = ["id", "sku_id", "sku_code", "sku_name", "qty", "status"]


def download(client, resource, fields):
    response = client.get(f"/api/v1/{resource}/export.csv")
    assert response.status_code == 200
    assert response.headers["content-type"] == "text/csv; charset=utf-8"
    assert response.headers["content-disposition"] == f'attachment; filename="{resource}.csv"'
    reader = csv.DictReader(StringIO(response.text, newline=""))
    assert reader.fieldnames == fields
    return response.content, list(reader)


def create(client, resource, **data):
    response = client.post(f"/api/v1/{resource}", json=data)
    assert response.status_code == 201
    return response.json()


def snapshot():
    with engine.connect() as connection:
        return {
            table.name: list(connection.execute(table.select().order_by(table.c.id)))
            for table in Base.metadata.sorted_tables
        }


@pytest.mark.parametrize(("resource", "fields"), [
    ("inventory", INVENTORY_FIELDS),
    ("purchase-orders", ORDER_FIELDS),
])
def test_empty_exports_have_headers(client, resource, fields):
    _, rows = download(client, resource, fields)
    assert rows == []


@pytest.mark.parametrize("resource", ["inventory", "purchase-orders"])
def test_exports_use_the_existing_api_key(client, resource):
    assert client.get(f"/api/v1/{resource}/export.csv", headers={"X-API-Key": "wrong"}).status_code == 401
    del client.headers["X-API-Key"]
    response = client.get(f"/api/v1/{resource}/export.csv")
    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid or missing API key"}


def test_exports_match_list_ids_and_keep_stock_and_orders_separate(client):
    padded = create(client, "skus", code="0007", name='Fixture, "small"\nBracket')
    plain = create(client, "skus", code="7", name="Plain")
    east = create(client, "suppliers", name='Fixture East, "A"')
    west = create(client, "suppliers", name="Fixture West")
    zero = create(client, "inventory", sku_id=plain["id"], on_hand=0, reorder_point=2, reorder_qty=6)
    first = create(client, "inventory", sku_id=padded["id"], supplier_id=east["id"], on_hand=12)
    second = create(client, "inventory", sku_id=padded["id"], supplier_id=west["id"], on_hand=3)
    received = create(client, "purchase-orders", sku_id=padded["id"], qty=10, status="received")
    sent = create(client, "purchase-orders", sku_id=plain["id"], qty=7, status="sent")
    before = snapshot()

    stock_bytes, stock = download(client, "inventory", INVENTORY_FIELDS)
    order_bytes, orders = download(client, "purchase-orders", ORDER_FIELDS)

    assert [int(row["id"]) for row in stock] == [zero["id"], first["id"], second["id"]]
    assert [int(row["id"]) for row in orders] == [received["id"], sent["id"]]
    assert [row["sku_code"] for row in stock] == ["7", "0007", "0007"]
    assert [row["sku_code"] for row in orders] == ["0007", "7"]
    assert stock[1]["sku_name"] == orders[0]["sku_name"] == padded["name"]
    assert stock[0]["supplier_id"] == stock[0]["supplier_name"] == ""
    assert (stock[1]["supplier_id"], stock[1]["supplier_name"]) == (str(east["id"]), east["name"])
    assert (stock[2]["supplier_id"], stock[2]["supplier_name"]) == (str(west["id"]), west["name"])
    assert (stock[0]["reorder_point"], stock[0]["reorder_qty"]) == ("2", "6")
    assert [int(row["on_hand"]) for row in stock] == [0, 12, 3]
    assert [(row["qty"], row["status"]) for row in orders] == [("10", "received"), ("7", "sent")]
    for resource, rows in [("inventory", stock), ("purchase-orders", orders)]:
        listed = client.get(f"/api/v1/{resource}").json()
        assert [(int(row["id"]), int(row["sku_id"])) for row in rows] == [
            (row["id"], row["sku_id"]) for row in listed
        ]
    assert download(client, "inventory", INVENTORY_FIELDS)[0] == stock_bytes
    assert download(client, "purchase-orders", ORDER_FIELDS)[0] == order_bytes
    assert snapshot() == before


def test_spreadsheet_text_escape_preserves_distinct_original_values(client):
    formula = create(client, "skus", code="=0007", name="\ufeff \t+1")
    leading_quote = create(client, "skus", code="'=0007", name="'Original")
    supplier = create(client, "suppliers", name="\tFixture")
    for item in (formula, leading_quote):
        create(client, "inventory", sku_id=item["id"], supplier_id=supplier["id"])
        create(client, "purchase-orders", sku_id=item["id"], qty=1)

    before = snapshot()
    _, stock = download(client, "inventory", INVENTORY_FIELDS)
    _, orders = download(client, "purchase-orders", ORDER_FIELDS)
    assert [row["supplier_name"] for row in stock] == ["'\tFixture", "'\tFixture"]
    for rows in (stock, orders):
        assert [row["sku_id"] for row in rows] == [str(formula["id"]), str(leading_quote["id"])]
        assert [row["sku_code"] for row in rows] == ["'=0007", "''=0007"]
        assert [row["sku_name"] for row in rows] == ["'\ufeff \t+1", "''Original"]
        assert [row["sku_code"][1:] for row in rows] == [formula["code"], leading_quote["code"]]
    assert snapshot() == before
