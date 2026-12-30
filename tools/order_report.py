"""Read SQLAlchemy's basic_association example through either installed driver."""
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

# Use the models in SQLAlchemy's verified source distribution. Its __main__
# writes to an in-memory database, so keep setup separate from the two reads.
from examples.association.basic_association import Base, Item, Order, OrderItem

WHEN = datetime(2026, 5, 20, 10, 45, 32, 123456)


@contextmanager
def session_for(url):
    engine = create_engine(url)
    try:
        with Session(engine) as session:
            yield session
    finally:
        engine.dispose()


def seed():
    Path("orders.db").touch(exist_ok=False)
    with session_for("sqlite:///orders.db") as session:
        Base.metadata.create_all(session.get_bind())
        mug = Item("SA Mug", 6.50)
        crowbar = Item("MySQL Crowbar", 16.99)
        hat = Item("SA Hat", 8.99)
        first = Order("john smith")
        first.order_date = WHEN
        first.order_items = [OrderItem(mug), OrderItem(crowbar, 10.99), OrderItem(hat)]
        # A second buyer paid full price for the crowbar but got a discount on the hat.
        second = Order("alice")
        second.order_date = datetime(2026, 5, 21)
        second.order_items = [OrderItem(crowbar), OrderItem(hat, 5.0)]
        session.add_all([first, second])
        session.commit()


def discounted(session, description):
    query = (select(Order).join(OrderItem).join(Item)
             .where(Item.description == description, Item.price > OrderItem.price))
    return [order.customer_name for order in session.scalars(query)]


def read(url):
    with session_for(url) as session:
        order = session.scalars(select(Order).filter_by(customer_name="john smith")).one()
        if type(order.order_id) is not int or order.order_id != 1 or order.customer_name != "john smith":
            raise ValueError("wrong order")
        if type(order.order_date) is not datetime or order.order_date != WHEN:
            raise ValueError("order timestamp mismatch")
        # The collection has no ORDER BY. Compare all lines including duplicates.
        lines = sorted((line.item.description, line.item.price, line.price) for line in order.order_items)
        if not all(tuple(map(type, line)) == (str, float, float) for line in lines):
            raise ValueError("order line type mismatch")
        if lines != [("MySQL Crowbar", 16.99, 10.99), ("SA Hat", 8.99, 8.99), ("SA Mug", 6.50, 6.50)]:
            raise ValueError("order line mismatch")
        sales = {name: discounted(session, name) for name in ("MySQL Crowbar", "SA Hat", "SA Mug")}
        if sales != {"MySQL Crowbar": ["john smith"], "SA Hat": ["alice"], "SA Mug": []}:
            raise ValueError("discounted customers mismatch")
        return dict(id=order.order_id, customer=order.customer_name, date=order.order_date.isoformat(),
                    items=lines, discounted=sales)
