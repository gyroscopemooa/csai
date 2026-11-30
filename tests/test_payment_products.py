import sqlite3
from dataclasses import replace
import pytest
from payment_verification import ExpectedPayment, ProviderPayment, PaymentMismatch
from payment_fulfillment import fulfill_verified_payment, bind_live_order
from payment_products import Purchase, init_product_orders, bind_product_order, product_grant

ORDER = ExpectedPayment('pg','merchant','order-1',24900)
PAID = ProviderPayment('pg','merchant','order-1','tx-1',24900,'KRW','paid')
PRODUCT = Purchase('workspace-a','education',{'sku':'pack','quantity':100})


@pytest.fixture
def db():
    c=sqlite3.connect(':memory:')
    c.row_factory=sqlite3.Row
    c.execute('PRAGMA foreign_keys=ON')
    init_product_orders(c)
    c.execute('CREATE TABLE granted(workspace TEXT,kind TEXT,quantity INTEGER)')
    c.execute('BEGIN IMMEDIATE')
    yield c
    c.close()


def handler(c,order_id,purchase):
    c.execute('INSERT INTO granted VALUES(?,?,?)',
              (purchase.workspace,purchase.kind,purchase.items['quantity']))


def test_saved_product_not_callback_data(db):
    items=dict(PRODUCT.items)
    bind_product_order(db,ORDER,replace(PRODUCT,items=items))
    items['quantity']=9999
    callback=product_grant({'education':handler})
    assert fulfill_verified_payment(db,PAID,callback)
    assert not fulfill_verified_payment(db,PAID,callback)
    assert [tuple(r) for r in db.execute('SELECT * FROM granted')]==[('workspace-a','education',100)]


@pytest.mark.parametrize('purchase',[
    Purchase('workspace-b','education',{'sku':'pack','quantity':100}),
    Purchase('workspace-a','education',{'sku':'pack','quantity':200}),
    Purchase('workspace-a','message',{'name':'email','quantity':100}),
])
def test_order_binding_cannot_change(db,purchase):
    bind_product_order(db,ORDER,PRODUCT)
    bind_product_order(db,ORDER,PRODUCT)
    with pytest.raises(PaymentMismatch):
        bind_product_order(db,ORDER,purchase)
    assert fulfill_verified_payment(db,PAID,product_grant({'education':handler}))
    assert tuple(db.execute('SELECT * FROM granted').fetchone())==('workspace-a','education',100)


@pytest.mark.parametrize('quantity',[0,-1,True,1.5,'100'])
def test_invalid_quantity_does_not_bind(db,quantity):
    with pytest.raises(PaymentMismatch):
        bind_product_order(db,ORDER,replace(PRODUCT,items={'sku':'pack','quantity':quantity}))
    assert db.execute('SELECT count(*) FROM live_payment_order').fetchone()[0]==0


def test_missing_handler_fails_closed(db):
    bind_product_order(db,ORDER,PRODUCT)
    with pytest.raises(PaymentMismatch):
        fulfill_verified_payment(db,PAID,product_grant({'message':handler}))
    assert db.execute('SELECT count(*) FROM verified_payment_receipt').fetchone()[0]==0
    assert fulfill_verified_payment(db,PAID,product_grant({'education':handler}))


def test_unbound_product_fails_closed(db):
    bind_live_order(db,ORDER)
    with pytest.raises(PaymentMismatch):
        fulfill_verified_payment(db,PAID,product_grant({'education':handler}))
    assert db.execute('SELECT count(*) FROM granted').fetchone()[0]==0
    assert db.execute('SELECT count(*) FROM verified_payment_receipt').fetchone()[0]==0
