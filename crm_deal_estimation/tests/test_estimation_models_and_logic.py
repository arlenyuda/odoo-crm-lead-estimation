import re

from psycopg2 import IntegrityError

from odoo.exceptions import UserError, ValidationError
from odoo.fields import Command
from odoo.tests import Form, tagged
from odoo.tools import mute_logger

from .common import CrmDealEstimationCommon


@tagged('post_install', '-at_install')
class TestEstimationModelsAndLogic(CrmDealEstimationCommon):

    def test_field_defaults_and_constraints(self):
        lead = self._create_opportunity(name='Default Check Deal')

        self.assertEqual(lead.estimation_code, 'New')
        self.assertEqual(lead.total_estimation_amount, 0.0)
        self.assertFalse(lead.is_high_value_deal)
        self.assertFalse(lead.last_reviewed_date)

        with mute_logger('odoo.sql_db'), self.cr.savepoint(), self.assertRaises(IntegrityError):
            self.env['crm.lead.estimation.line'].create({
                'lead_id': lead.id,
                'name': 'Invalid Discount Negative',
                'category': 'service',
                'quantity': 1.0,
                'unit_price': 1_000_000.0,
                'discount': -1.0,
            })

        with mute_logger('odoo.sql_db'), self.cr.savepoint(), self.assertRaises(IntegrityError):
            self.env['crm.lead.estimation.line'].create({
                'lead_id': lead.id,
                'name': 'Invalid Discount Over 100',
                'category': 'service',
                'quantity': 1.0,
                'unit_price': 1_000_000.0,
                'discount': 101.0,
            })

        with mute_logger('odoo.sql_db'), self.cr.savepoint(), self.assertRaises(IntegrityError):
            self.env['crm.lead.estimation.line'].create({
                'lead_id': lead.id,
                'name': 'Invalid Negative Qty',
                'category': 'hardware',
                'quantity': -2.0,
                'unit_price': 1_000_000.0,
            })

        with mute_logger('odoo.sql_db'), self.cr.savepoint(), self.assertRaises(IntegrityError):
            self.env['crm.lead.estimation.line'].create({
                'lead_id': lead.id,
                'name': 'Invalid Negative Price',
                'category': 'hardware',
                'quantity': 1.0,
                'unit_price': -500_000.0,
            })

        with self.assertRaises(ValidationError):
            self.env['crm.stage'].create({
                'name': 'Invalid Won Review Stage',
                'is_won': True,
                'is_review_stage': True,
            })

    def test_crm_settings_override_defaults_and_threshold(self):
        Line = self.env['crm.lead.estimation.line']
        Lead = self.env['crm.lead']

        self.assertEqual(Line._get_default_unit_price('service'), 5_000_000.0)
        self.assertEqual(Line._get_default_unit_price('hardware'), 15_000_000.0)
        self.assertEqual(Line._get_default_unit_price('license'), 2_500_000.0)
        self.assertEqual(Line._get_discount_warning_threshold(), 30.0)
        self.assertEqual(Lead._get_high_value_threshold(), 50_000_000.0)

        settings = self.env['res.config.settings'].create({
            'high_value_deal_threshold': 75_000_000.0,
            'estimation_discount_warning_threshold': 20.0,
            'estimation_default_price_service': 7_500_000.0,
            'estimation_default_price_hardware': 20_000_000.0,
            'estimation_default_price_license': 3_500_000.0,
        })
        settings.execute()

        self.assertEqual(Line._get_default_unit_price('service'), 7_500_000.0)
        self.assertEqual(Line._get_default_unit_price('hardware'), 20_000_000.0)
        self.assertEqual(Line._get_default_unit_price('license'), 3_500_000.0)
        self.assertEqual(Line._get_discount_warning_threshold(), 20.0)
        self.assertEqual(Lead._get_high_value_threshold(), 75_000_000.0)

        lead = self._create_opportunity(name='Custom Discount Threshold Deal')
        line_over = Line.new({
            'lead_id': lead.id,
            'name': 'Discount 25%',
            'category': 'service',
            'discount': 25.0,
        })
        self.assertIn('warning', line_over._onchange_discount())
        line_at = Line.new({
            'lead_id': lead.id,
            'name': 'Discount 20%',
            'category': 'service',
            'discount': 20.0,
        })
        self.assertFalse(line_at._onchange_discount())

    def test_action_mark_reviewed_sets_timestamp(self):
        lead = self._create_opportunity(name='Manual Review Deal')
        self.assertFalse(lead.last_reviewed_date)

        lead.action_mark_reviewed()

        self.assertTrue(lead.last_reviewed_date)

    def test_compute_subtotal_total_and_high_value_multirecord(self):
        leads = self.env['crm.lead'].create([
            {
                'name': 'Below Threshold Deal',
                'type': 'opportunity',
                'user_id': self.user_salesman_a.id,
                'team_id': self.team_a.id,
                'stage_id': self.stage_new.id,
                'estimation_line_ids': [
                    Command.create({
                        'name': 'Implementation Service',
                        'category': 'service',
                        'quantity': 1.0,
                        'unit_price': 49_999_999.0,
                        'discount': 0.0,
                    }),
                ],
            },
            {
                'name': 'At Threshold Deal',
                'type': 'opportunity',
                'user_id': self.user_salesman_a.id,
                'team_id': self.team_a.id,
                'stage_id': self.stage_new.id,
                'estimation_line_ids': [
                    Command.create({
                        'name': 'Server Hardware',
                        'category': 'hardware',
                        'quantity': 2.0,
                        'unit_price': 25_000_000.0,
                        'discount': 20.0,
                    }),
                    Command.create({
                        'name': 'Enterprise License',
                        'category': 'license',
                        'quantity': 4.0,
                        'unit_price': 2_500_000.0,
                        'discount': 0.0,
                    }),
                ],
            },
        ])

        lead_low, lead_high = leads
        self.assertAlmostEqual(lead_low.estimation_line_ids.subtotal, 49_999_999.0)
        self.assertAlmostEqual(lead_low.total_estimation_amount, 49_999_999.0)
        self.assertFalse(lead_low.is_high_value_deal)

        self.assertAlmostEqual(lead_high.estimation_line_ids[0].subtotal, 40_000_000.0)
        self.assertAlmostEqual(lead_high.estimation_line_ids[1].subtotal, 10_000_000.0)
        self.assertAlmostEqual(lead_high.total_estimation_amount, 50_000_000.0)
        self.assertTrue(lead_high.is_high_value_deal)

        settings = self.env['res.config.settings'].create({
            'high_value_deal_threshold': 60_000_000.0,
        })
        settings.execute()
        lead_high.invalidate_recordset(['is_high_value_deal'])
        self.assertFalse(lead_high.is_high_value_deal)

    def test_onchange_category_and_discount_warning(self):
        lead = self._create_opportunity(name='Onchange Test Deal')

        with Form(lead) as lead_form:
            with lead_form.estimation_line_ids.new() as line_form:
                line_form.name = 'Hardware Pack'
                line_form.discount = 15.0
                line_form.category = 'hardware'
                self.assertEqual(line_form.unit_price, 15_000_000.0)
                self.assertEqual(line_form.discount, 0.0)

                line_form.discount = 10.0
                line_form.category = 'license'
                self.assertEqual(line_form.unit_price, 2_500_000.0)
                self.assertEqual(line_form.discount, 0.0)

        line_warn = self.env['crm.lead.estimation.line'].new({
            'lead_id': lead.id,
            'name': 'Discounted Line',
            'category': 'service',
            'quantity': 1.0,
            'unit_price': 5_000_000.0,
            'discount': 35.0,
        })
        res_warn = line_warn._onchange_discount()
        self.assertIsInstance(res_warn, dict)
        self.assertIn('warning', res_warn)
        self.assertEqual(res_warn['warning'].get('type'), 'notification')
        self.assertTrue(res_warn['warning'].get('title'))
        self.assertTrue(res_warn['warning'].get('message'))

        line_ok = self.env['crm.lead.estimation.line'].new({
            'lead_id': lead.id,
            'name': 'Boundary Discount Line',
            'category': 'service',
            'quantity': 1.0,
            'unit_price': 5_000_000.0,
            'discount': 30.0,
        })
        self.assertFalse(line_ok._onchange_discount())

    def test_create_sequence_only_when_lines_present(self):
        leads = self.env['crm.lead'].create([
            {
                'name': 'No Lines Deal',
                'type': 'opportunity',
                'user_id': self.user_salesman_a.id,
                'team_id': self.team_a.id,
                'stage_id': self.stage_new.id,
            },
            {
                'name': 'Empty List Lines Deal',
                'type': 'opportunity',
                'user_id': self.user_salesman_a.id,
                'team_id': self.team_a.id,
                'stage_id': self.stage_new.id,
                'estimation_line_ids': [],
            },
            {
                'name': 'With Lines Deal',
                'type': 'opportunity',
                'user_id': self.user_salesman_a.id,
                'team_id': self.team_a.id,
                'stage_id': self.stage_new.id,
                'estimation_line_ids': [
                    Command.create({
                        'name': 'Initial Consulting',
                        'category': 'service',
                        'quantity': 1.0,
                        'unit_price': 5_000_000.0,
                    }),
                ],
            },
        ])

        lead_no_lines, lead_empty, lead_with_lines = leads
        self.assertEqual(lead_no_lines.estimation_code, 'New')
        self.assertEqual(lead_empty.estimation_code, 'New')
        self.assertRegex(lead_with_lines.estimation_code, r'^EST/\d{4}/\d{4}$')

        lead_no_lines.write({
            'estimation_line_ids': [
                Command.create({
                    'name': 'Added Later',
                    'category': 'license',
                    'quantity': 2.0,
                    'unit_price': 2_500_000.0,
                }),
            ],
        })
        self.assertRegex(lead_no_lines.estimation_code, r'^EST/\d{4}/\d{4}$')
        self.assertNotEqual(lead_no_lines.estimation_code, lead_with_lines.estimation_code)

    def test_expected_revenue_sync_all_paths(self):
        lead = self._create_opportunity(
            name='Sync Revenue Deal',
            lines=[
                {
                    'name': 'Line 1',
                    'category': 'service',
                    'quantity': 2.0,
                    'unit_price': 10_000_000.0,
                },
            ],
        )
        self.assertAlmostEqual(lead.expected_revenue, 20_000_000.0)

        lead.write({
            'estimation_line_ids': [
                Command.create({
                    'name': 'Line 2',
                    'category': 'hardware',
                    'quantity': 1.0,
                    'unit_price': 15_000_000.0,
                }),
            ],
        })
        self.assertAlmostEqual(lead.expected_revenue, 35_000_000.0)

        line_2 = lead.estimation_line_ids.filtered(lambda l: l.name == 'Line 2')
        line_2.write({'quantity': 2.0})
        self.assertAlmostEqual(lead.expected_revenue, 50_000_000.0)

        line_2.unlink()
        self.assertAlmostEqual(lead.expected_revenue, 20_000_000.0)

        lead.write({'expected_revenue': 25_000_000.0})
        self.assertAlmostEqual(lead.expected_revenue, 25_000_000.0)

        lead.estimation_line_ids.unlink()
        self.assertAlmostEqual(lead.total_estimation_amount, 0.0)
        self.assertAlmostEqual(lead.expected_revenue, 0.0)

    def test_review_stage_transition_sets_last_reviewed_date(self):
        lead = self._create_opportunity(name='Stage Review Transition Deal')
        self.assertFalse(lead.last_reviewed_date)

        lead.write({'stage_id': self.stage_qualified.id})
        self.assertFalse(lead.last_reviewed_date)

        lead.write({'stage_id': self.stage_review.id})
        self.assertTrue(lead.last_reviewed_date)

    def test_won_validation_blocks_unreviewed_high_value_via_action_and_write(self):
        high_lead = self._create_opportunity(
            name='High Value Unreviewed Deal',
            lines=[
                {
                    'name': 'Enterprise Suite',
                    'category': 'license',
                    'quantity': 1.0,
                    'unit_price': 60_000_000.0,
                },
            ],
        )
        self.assertTrue(high_lead.is_high_value_deal)
        self.assertFalse(high_lead.last_reviewed_date)

        with self.assertRaises(UserError):
            high_lead.action_set_won()
        with self.assertRaises(UserError):
            high_lead.action_set_won_rainbowman()
        with self.assertRaises(UserError):
            high_lead.write({'stage_id': self.stage_won.id})

        self.assertFalse(high_lead.last_reviewed_date)
        self.assertNotEqual(high_lead.stage_id, self.stage_won)

        high_lead.write({'stage_id': self.stage_review.id})
        self.assertTrue(high_lead.last_reviewed_date)
        high_lead.action_set_won_rainbowman()
        self.assertEqual(high_lead.won_status, 'won')

        low_lead = self._create_opportunity(
            name='Low Value Deal',
            lines=[
                {
                    'name': 'Small Support',
                    'category': 'service',
                    'quantity': 1.0,
                    'unit_price': 5_000_000.0,
                },
            ],
        )
        self.assertFalse(low_lead.is_high_value_deal)
        low_lead.action_set_won()
        self.assertEqual(low_lead.won_status, 'won')

    def test_rpc_context_flags_cannot_bypass_won_or_sync(self):
        high_lead = self._create_opportunity(
            name='Context Bypass Attempt Deal',
            lines=[
                {
                    'name': 'Enterprise Package',
                    'category': 'license',
                    'quantity': 1.0,
                    'unit_price': 60_000_000.0,
                },
            ],
        )
        with self.assertRaises(UserError):
            high_lead.with_context(skip_won_validation=True).write({
                'stage_id': self.stage_won.id,
            })

        lead_empty = self._create_opportunity(name='Context Skip Sync Deal')
        lead_empty.with_context(skip_estimation_sync=True).write({
            'estimation_line_ids': [
                Command.create({
                    'name': 'Forced Line',
                    'category': 'service',
                    'quantity': 2.0,
                    'unit_price': 10_000_000.0,
                }),
            ],
        })
        self.assertAlmostEqual(lead_empty.expected_revenue, 20_000_000.0)
        self.assertRegex(lead_empty.estimation_code, r'^EST/\d{4}/\d{4}$')

    def test_rewinning_lost_deal_and_direct_won_create_enforce_validation(self):
        lead = self._create_opportunity(
            name='Re-Win Lost Deal',
            lines=[
                {
                    'name': 'Small Initial Item',
                    'category': 'service',
                    'quantity': 1.0,
                    'unit_price': 5_000_000.0,
                },
            ],
        )
        lead.action_set_won()
        won_stage = lead.stage_id
        self.assertTrue(won_stage.is_won)

        # Odoo 19 requires moving out of a Won stage before marking Lost
        lead.write({'stage_id': self.stage_qualified.id})
        lead.action_set_lost()
        self.assertEqual(lead.won_status, 'lost')

        lead.write({
            'estimation_line_ids': [
                Command.create({
                    'name': 'Big Upsell',
                    'category': 'hardware',
                    'quantity': 4.0,
                    'unit_price': 15_000_000.0,
                }),
            ],
        })
        self.assertTrue(lead.is_high_value_deal)
        self.assertFalse(lead.last_reviewed_date)

        with self.assertRaises(UserError):
            lead.write({'stage_id': won_stage.id})
        with self.assertRaises(UserError):
            lead.action_set_won()

        # Creating a high-value opportunity directly in a Won stage must also raise UserError
        with self.assertRaises(UserError):
            self._create_opportunity(
                name='Direct Won Create High Deal',
                stage_id=won_stage.id,
                lines=[
                    {
                        'name': 'Instant Enterprise Deal',
                        'category': 'hardware',
                        'quantity': 4.0,
                        'unit_price': 15_000_000.0,
                    },
                ],
            )

    def test_last_reviewed_date_is_readonly_in_form_view(self):
        lead = self._create_opportunity(name='Readonly Review Field Deal')
        with Form(lead) as lead_form:
            with self.assertRaises(AssertionError):
                lead_form.last_reviewed_date = '2099-12-31 00:00:00'

    def test_settings_reject_negative_values_and_recompute_raw_leads(self):
        with self.assertRaises(ValidationError):
            self.env['res.config.settings'].create({
                'high_value_deal_threshold': -100.0,
            }).execute()

        with self.assertRaises(ValidationError):
            self.env['res.config.settings'].create({
                'estimation_default_price_service': -500.0,
            }).execute()

        with self.assertRaises(ValidationError):
            self.env['res.config.settings'].create({
                'estimation_discount_warning_threshold': -5.0,
            }).execute()

        with self.assertRaises(ValidationError):
            self.env['res.config.settings'].create({
                'estimation_discount_warning_threshold': 105.0,
            }).execute()

        raw_lead = self._create_opportunity(
            name='Raw Lead Threshold Recompute',
            type='lead',
            lines=[
                {
                    'name': 'Big Lead Line',
                    'category': 'hardware',
                    'quantity': 4.0,
                    'unit_price': 15_000_000.0,
                },
            ],
        )
        self.assertTrue(raw_lead.is_high_value_deal)

        self.env['res.config.settings'].create({
            'high_value_deal_threshold': 70_000_000.0,
        }).execute()
        raw_lead.invalidate_recordset(['is_high_value_deal'])
        self.assertFalse(raw_lead.is_high_value_deal)

    def test_cascading_lead_unlink_deletes_estimation_lines_cleanly(self):
        lead = self._create_opportunity(
            name='Cascade Delete Deal',
            lines=[
                {
                    'name': 'Cascade Item 1',
                    'category': 'service',
                    'quantity': 1.0,
                    'unit_price': 5_000_000.0,
                },
                {
                    'name': 'Cascade Item 2',
                    'category': 'license',
                    'quantity': 2.0,
                    'unit_price': 2_500_000.0,
                },
            ],
        )
        line_ids = lead.estimation_line_ids.ids
        self.assertEqual(len(line_ids), 2)

        lead.unlink()

        self.assertFalse(lead.exists())
        self.assertFalse(self.env['crm.lead.estimation.line'].browse(line_ids).exists())

