"""Regression checks for free manual calendars and paid booking intake."""
import unittest
from store import ADD, PACK, entitlements, customer_booking_enabled, dump

def workspace(plan='free', addons=()):
    return {'owner':'booking-plan-regression','plan':plan,'addons':dump(list(addons))}

class BookingPlanEntitlements(unittest.TestCase):
    def test_free_calendar_is_not_customer_intake(self):
        w=workspace()
        self.assertIn('calendar',entitlements(w))
        self.assertFalse(customer_booking_enabled(w))
        self.assertNotIn('change_booking',entitlements(w))
        self.assertNotIn('external_booking',entitlements(w))

    def test_paid_base_without_booking_addon_is_manual_only(self):
        self.assertFalse(customer_booking_enabled(workspace('lite')))

    def test_automation_and_external_are_separate(self):
        w=workspace('lite',['auto_booking'])
        self.assertTrue(customer_booking_enabled(w))
        self.assertIn('change_booking',entitlements(w))
        self.assertNotIn('external_booking',entitlements(w))
        w=workspace('lite',['external_booking'])
        self.assertFalse(customer_booking_enabled(w))
        self.assertIn('google_calendar',entitlements(w))
        self.assertNotIn('change_booking',entitlements(w))

    def test_bundle_and_legacy(self):
        w=workspace('lite',['booking_pack'])
        self.assertTrue({'calendar','auto_booking','change_booking','external_booking','google_calendar','booking_alert'} <= entitlements(w))
        self.assertTrue(customer_booking_enabled(workspace('lite',['calendar'])))
        self.assertEqual(24900, PACK['booking_pack']['price'])
        self.assertEqual([9900,14900,9900],[ADD[k]['price'] for k in ('auto_booking','external_booking','booking_alert')])

if __name__=='__main__':
    unittest.main()
