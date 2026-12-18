# Copyright 2021 Tecnativa - Carlos Roca
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
from odoo import fields
from odoo.tests import Form

from odoo.addons.base.tests.common import BaseCommon


class TestStockReserve(BaseCommon):
    _test_user_groups = None

    @classmethod
    def setUpClass(self):
        super().setUpClass()
        self.env["res.config.settings"].create(
            {
                "group_stock_multi_locations": True,
            }
        ).set_values()
        warehouse_form = Form(self.env["stock.warehouse"])
        warehouse_form.name = "Test warehouse"
        warehouse_form.code = "TEST"
        self.warehouse = warehouse_form.save()
        product_form = Form(self.env["product.product"])
        product_form.name = "Test Product"
        product_form.type = "consu"
        product_form.is_storable = True
        self.product = product_form.save()
        self.env["stock.quant"].create(
            {
                "product_id": self.product.id,
                "location_id": self.warehouse.lot_stock_id.id,
                "quantity": 10.0,
            }
        )

    def _create_stock_reservation(self, qty):
        form_reservation = Form(self.env["stock.reservation"])
        form_reservation.product_id = self.product
        form_reservation.product_uom_qty = qty
        form_reservation.location_id = self.warehouse.lot_stock_id
        return form_reservation.save()

    def test_reservation_and_reservation_release(self):
        reservation_1 = self._create_stock_reservation(6)
        reservation_1.reserve()
        self.assertFalse(reservation_1.picking_id)
        self.assertEqual(self.product.virtual_available, 4)
        reservation_2 = self._create_stock_reservation(1)
        reservation_2.reserve()
        self.assertFalse(reservation_2.picking_id)
        self.assertEqual(self.product.virtual_available, 3)
        reservation_1.release_reserve()
        self.assertEqual(self.product.virtual_available, 9)

    def test_cron_release(self):
        reservation_1 = self._create_stock_reservation(6)
        reservation_1.date_validity = fields.Date.from_string("2021-01-01")
        reservation_1.reserve()
        self.assertFalse(reservation_1.picking_id)
        self.assertEqual(self.product.virtual_available, 4)
        self.env["stock.reservation"].release_validity_exceeded()
        self.assertEqual(self.product.virtual_available, 10)

    def test_cron_reserve(self):
        reservation_1 = self._create_stock_reservation(11)
        reservation_1.reserve()
        self.assertFalse(reservation_1.picking_id)
        self.assertEqual(reservation_1.state, "partially_available")
        self.env["stock.quant"].create(
            {
                "product_id": self.product.id,
                "location_id": self.warehouse.lot_stock_id.id,
                "quantity": 10.0,
            }
        )
        self.env["stock.reservation"].assign_waiting_confirmed_reserve_moves()
        self.assertEqual(reservation_1.state, "assigned")
        self.assertEqual(self.product.virtual_available, 9)

    def test_reservation_count_and_actions(self):
        """The product and its template count and open their reservations."""
        reservation = self._create_stock_reservation(6)
        reservation.reserve()
        template = self.product.product_tmpl_id
        self.assertEqual(self.product.reservation_count, 6)
        self.assertEqual(template.reservation_count, 6)

        action = self.product.action_view_reservations()
        self.assertEqual(action["domain"], [("product_id", "=", self.product.id)])
        self.assertEqual(action["context"]["default_product_id"], self.product.id)
        action = template.action_view_reservations()
        self.assertEqual(action["domain"], [("product_id", "in", [self.product.id])])
        self.assertEqual(action["context"]["default_product_id"], self.product.id)

    def test_release_validity_exceeded_of_given_reservations(self):
        """The cron releases only the given expired reservations."""
        reservation_1 = self._create_stock_reservation(2)
        reservation_2 = self._create_stock_reservation(3)
        (reservation_1 | reservation_2).date_validity = fields.Date.from_string(
            "2021-01-01"
        )
        (reservation_1 | reservation_2).reserve()
        self.env["stock.reservation"].release_validity_exceeded(ids=reservation_1.ids)
        self.assertEqual(reservation_1.state, "cancel")
        self.assertEqual(reservation_2.state, "assigned")
        self.assertEqual(self.product.virtual_available, 7)

    def test_unlink_releases_the_reservation(self):
        reservation = self._create_stock_reservation(6)
        reservation.reserve()
        self.assertEqual(self.product.virtual_available, 4)
        reservation.unlink()
        self.assertEqual(self.product.virtual_available, 10)

    def test_open_move(self):
        reservation = self._create_stock_reservation(1)
        action = reservation.open_move()
        self.assertEqual(action["res_id"], reservation.move_id.id)
        self.assertEqual(
            action["views"], [(self.env.ref("stock.view_move_form").id, "form")]
        )

    def test_quantity_change_reserves_when_stock_allows(self):
        """A partially available reservation is reserved again on a new quantity."""
        reservation = self._create_stock_reservation(11)
        reservation.reserve()
        self.assertEqual(reservation.state, "partially_available")
        self.env["stock.quant"].create(
            {
                "product_id": self.product.id,
                "location_id": self.warehouse.lot_stock_id.id,
                "quantity": 10.0,
            }
        )
        reservation.product_uom_qty = 12
        self.assertEqual(reservation.state, "assigned")
        self.assertEqual(self.product.virtual_available, 8)

    def test_default_locations(self):
        """Defaults follow the given operation type and source location."""
        reservation_model = self.env["stock.reservation"]
        defaults = reservation_model.with_context(default_product_qty=5).default_get(
            ["product_qty", "location_id"]
        )
        self.assertNotIn("product_qty", defaults)
        self.assertTrue(defaults["location_id"])
        defaults = reservation_model.with_context(
            default_picking_type_id=self.warehouse.out_type_id.id,
            default_location_id=self.warehouse.lot_stock_id.id,
        ).default_get(["location_id"])
        self.assertEqual(defaults["picking_type_id"], self.warehouse.out_type_id.id)
        self.assertEqual(defaults["location_id"], self.warehouse.lot_stock_id.id)

    def test_location_from_unknown_reference(self):
        reservation_model = self.env["stock.reservation"]
        self.assertFalse(reservation_model.get_location_from_ref("stock.no_such_ref"))
        self.assertIsNone(
            reservation_model._get_state_domain_release_reserve("reserve")
        )
        self.assertEqual(
            reservation_model._get_state_domain_release_reserve("release"), "cancel"
        )
        self.assertIsNone(reservation_model._get_state_domain_release_reserve("other"))
