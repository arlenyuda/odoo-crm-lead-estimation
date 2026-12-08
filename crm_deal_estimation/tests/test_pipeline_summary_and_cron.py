from datetime import timedelta

from odoo import fields
from odoo.tests import tagged

from .common import CrmDealEstimationCommon

EXPECTED_SUMMARY_RECORD_KEYS = {
    'id',
    'name',
    'estimation_code',
    'partner_id',
    'stage_id',
    'total_estimation_amount',
    'last_reviewed_date',
}


@tagged('post_install', '-at_install')
class TestPipelineSummaryAndCron(CrmDealEstimationCommon):

    def _create_valued_opportunity(self, name, amount, **extra_vals):
        return self._create_opportunity(
            name=name,
            lines=[
                {
                    'name': f'{name} Item',
                    'category': 'service',
                    'quantity': 1.0,
                    'unit_price': amount,
                },
            ],
            **extra_vals,
        )

    def test_summary_salesperson_scope_and_strict_fields(self):
        self._create_valued_opportunity('Deal A 60M', 60_000_000.0)
        self._create_valued_opportunity('Deal A 90M', 90_000_000.0)
        self._create_valued_opportunity('Deal A 120M', 120_000_000.0)
        self._create_valued_opportunity('Deal A Low 10M', 10_000_000.0)
        self._create_valued_opportunity(
            'Deal B 150M',
            150_000_000.0,
            user_id=self.user_salesman_b.id,
            team_id=self.team_b.id,
        )

        summary = self.env['crm.lead'].with_user(
            self.user_salesman_a
        ).get_high_priority_pipeline_summary(limit=2)

        self.assertEqual(summary['total_count'], 4)
        self.assertEqual(summary['high_value_count'], 3)
        self.assertAlmostEqual(summary['total_estimation_amount'], 280_000_000.0)
        self.assertAlmostEqual(summary['high_value_total_amount'], 270_000_000.0)
        self.assertEqual(len(summary['records']), 2)
        self.assertEqual(
            [rec['name'] for rec in summary['records']],
            ['Deal A 120M', 'Deal A 90M'],
        )
        for rec in summary['records']:
            self.assertEqual(set(rec.keys()), EXPECTED_SUMMARY_RECORD_KEYS)

    def test_summary_excludes_won_lost_zero_prob_and_leads(self):
        active_deal = self._create_valued_opportunity('Active High Deal', 70_000_000.0)
        won_deal = self._create_valued_opportunity('Won High Deal', 80_000_000.0)
        won_deal.action_mark_reviewed()
        won_deal.action_set_won()

        lost_deal = self._create_valued_opportunity('Lost High Deal', 85_000_000.0)
        lost_deal.action_set_lost()

        self._create_valued_opportunity(
            'Zero Prob High Deal',
            90_000_000.0,
            probability=0.0,
        )
        self._create_valued_opportunity(
            'Raw Lead High Deal',
            95_000_000.0,
            type='lead',
        )

        summary = self.env['crm.lead'].with_user(
            self.user_salesman_a
        ).get_high_priority_pipeline_summary(limit=20)

        self.assertEqual(summary['high_value_count'], 1)
        self.assertEqual([rec['id'] for rec in summary['records']], [active_deal.id])

    def test_summary_sales_manager_team_and_fallback_scope(self):
        deal_team_a = self._create_valued_opportunity(
            'Team A Member Deal',
            65_000_000.0,
            user_id=self.user_salesman_a.id,
            team_id=self.team_a.id,
        )
        deal_manager_own = self._create_valued_opportunity(
            'Manager Own Deal',
            75_000_000.0,
            user_id=self.user_sales_manager.id,
            team_id=self.team_a.id,
        )
        deal_team_b = self._create_valued_opportunity(
            'Team B Deal',
            85_000_000.0,
            user_id=self.user_salesman_b.id,
            team_id=self.team_b.id,
        )

        team_mgr_summary = self.env['crm.lead'].with_user(
            self.user_sales_manager
        ).get_high_priority_pipeline_summary(limit=20)
        team_mgr_ids = {rec['id'] for rec in team_mgr_summary['records']}
        self.assertEqual(team_mgr_ids, {deal_team_a.id, deal_manager_own.id})
        self.assertNotIn(deal_team_b.id, team_mgr_ids)

        global_mgr_summary = self.env['crm.lead'].with_user(
            self.user_sales_manager_no_team
        ).get_high_priority_pipeline_summary(limit=20)
        global_mgr_ids = {rec['id'] for rec in global_mgr_summary['records']}
        self.assertTrue(
            {deal_team_a.id, deal_manager_own.id, deal_team_b.id}.issubset(global_mgr_ids)
        )

    def test_summary_constant_query_count_no_n_plus_1(self):
        partners = self.env['res.partner'].create([
            {'name': f'Perf Customer {idx}', 'is_company': True}
            for idx in range(10)
        ])
        for idx in range(2):
            self._create_valued_opportunity(
                f'Perf Deal Init {idx}',
                60_000_000.0 + idx,
                partner_id=partners[idx].id,
            )

        LeadSalesman = self.env['crm.lead'].with_user(self.user_salesman_a)
        self.env.flush_all()
        # Warm up registry/rule caches before measuring
        LeadSalesman.get_high_priority_pipeline_summary(limit=20)

        self.env.invalidate_all()
        before_small = self.cr.sql_log_count
        res_small = LeadSalesman.get_high_priority_pipeline_summary(limit=20)
        queries_small = self.cr.sql_log_count - before_small

        for idx in range(2, 10):
            self._create_valued_opportunity(
                f'Perf Deal Extra {idx}',
                70_000_000.0 + idx,
                partner_id=partners[idx].id,
            )

        self.env.flush_all()
        self.env.invalidate_all()
        before_large = self.cr.sql_log_count
        res_large = LeadSalesman.get_high_priority_pipeline_summary(limit=20)
        queries_large = self.cr.sql_log_count - before_large

        self.assertEqual(res_small['high_value_count'], 2)
        self.assertEqual(res_large['high_value_count'], 10)
        self.assertLessEqual(queries_large, queries_small)
        self.assertLessEqual(queries_large, 10)

    def test_summary_limit_bounds_and_invalid_input(self):
        LeadSalesman = self.env['crm.lead'].with_user(self.user_salesman_a)
        res_invalid = LeadSalesman.get_high_priority_pipeline_summary(limit='not-a-number')
        self.assertEqual(res_invalid['limit'], 20)

        res_capped = LeadSalesman.get_high_priority_pipeline_summary(limit=9999)
        self.assertEqual(res_capped['limit'], 500)

        res_min = LeadSalesman.get_high_priority_pipeline_summary(limit=0)
        self.assertEqual(res_min['limit'], 1)

    def _set_lead_write_date(self, leads, dt):
        self.env.flush_all()
        self.cr.execute(
            'UPDATE crm_lead SET write_date = %s WHERE id = ANY(%s)',
            (dt, leads.ids),
        )
        leads.invalidate_recordset(['write_date'])

    def test_cron_xml_configuration(self):
        cron = self.env.ref('crm_deal_estimation.ir_cron_flag_stale_high_value_deals')
        self.assertEqual(cron.interval_number, 1)
        self.assertEqual(cron.interval_type, 'days')
        self.assertTrue(cron.active)
        self.assertEqual(cron.model_id.model, 'crm.lead')
        self.assertIn('_cron_flag_stale_high_value_deals()', cron.code)

    def test_cron_flags_stale_deals_and_avoids_duplicates(self):
        stale_dt = fields.Datetime.now() - timedelta(days=8)
        stale_never_reviewed = self._create_valued_opportunity(
            'Stale Never Reviewed',
            60_000_000.0,
        )
        stale_old_review = self._create_valued_opportunity(
            'Stale Old Review',
            70_000_000.0,
            last_reviewed_date=stale_dt,
        )
        self._set_lead_write_date(stale_never_reviewed | stale_old_review, stale_dt)

        created_count = self.env['crm.lead']._cron_flag_stale_high_value_deals()
        self.assertGreaterEqual(created_count, 2)

        act_type = self.env.ref('crm_deal_estimation.mail_activity_type_stale_deal')
        today = fields.Date.context_today(stale_never_reviewed)

        for lead in (stale_never_reviewed, stale_old_review):
            activities = lead.activity_ids.filtered(
                lambda a: a.activity_type_id == act_type and a.active
            )
            self.assertEqual(len(activities), 1)
            self.assertEqual(activities.user_id, self.user_salesman_a)
            self.assertEqual(activities.date_deadline, today)

        # Second run must not create duplicates while open activities exist
        self.env['crm.lead']._cron_flag_stale_high_value_deals()
        for lead in (stale_never_reviewed, stale_old_review):
            activities = lead.activity_ids.filtered(
                lambda a: a.activity_type_id == act_type and a.active
            )
            self.assertEqual(len(activities), 1)

        # Completing the activity allows a new follow-up on a future run if still stale
        stale_never_reviewed.activity_ids.filtered(
            lambda a: a.activity_type_id == act_type
        ).action_done()
        self._set_lead_write_date(stale_never_reviewed, stale_dt)
        self.env['crm.lead']._cron_flag_stale_high_value_deals()
        activities_after = stale_never_reviewed.activity_ids.filtered(
            lambda a: a.activity_type_id == act_type and a.active
        )
        self.assertEqual(len(activities_after), 1)

    def test_cron_skips_fresh_won_lost_and_low_value_deals(self):
        stale_dt = fields.Datetime.now() - timedelta(days=10)
        recent_dt = fields.Datetime.now() - timedelta(days=2)

        fresh_unreviewed = self._create_valued_opportunity(
            'Fresh Unreviewed Deal',
            60_000_000.0,
        )
        recently_reviewed = self._create_valued_opportunity(
            'Recently Reviewed Old Write Deal',
            65_000_000.0,
            last_reviewed_date=recent_dt,
        )
        won_stale = self._create_valued_opportunity(
            'Won Stale Deal',
            70_000_000.0,
            last_reviewed_date=stale_dt,
        )
        won_stale.action_set_won()

        lost_stale = self._create_valued_opportunity(
            'Lost Stale Deal',
            75_000_000.0,
        )
        lost_stale.action_set_lost()

        low_value_stale = self._create_valued_opportunity(
            'Low Value Stale Deal',
            10_000_000.0,
        )

        self._set_lead_write_date(
            recently_reviewed | won_stale | lost_stale | low_value_stale,
            stale_dt,
        )

        self.env['crm.lead']._cron_flag_stale_high_value_deals()

        act_type = self.env.ref('crm_deal_estimation.mail_activity_type_stale_deal')
        for lead in (
            fresh_unreviewed,
            recently_reviewed,
            won_stale,
            lost_stale,
            low_value_stale,
        ):
            matching = lead.activity_ids.filtered(lambda a: a.activity_type_id == act_type)
            self.assertFalse(matching, f"Unexpected stale activity on {lead.name}")

    def test_cron_fallback_when_salesperson_empty(self):
        stale_dt = fields.Datetime.now() - timedelta(days=9)

        lead_team_fallback = self._create_valued_opportunity(
            'No Salesperson With Team Leader',
            60_000_000.0,
            user_id=False,
            team_id=self.team_a.id,
        )
        lead_no_owner = self._create_valued_opportunity(
            'No Salesperson No Team Leader',
            60_000_000.0,
            user_id=False,
            team_id=self.team_b.id,
        )
        self._set_lead_write_date(lead_team_fallback | lead_no_owner, stale_dt)

        self.env['crm.lead']._cron_flag_stale_high_value_deals()

        act_type = self.env.ref('crm_deal_estimation.mail_activity_type_stale_deal')
        fallback_acts = lead_team_fallback.activity_ids.filtered(
            lambda a: a.activity_type_id == act_type and a.active
        )
        self.assertEqual(len(fallback_acts), 1)
        self.assertEqual(fallback_acts.user_id, self.user_sales_manager)

        orphan_acts = lead_no_owner.activity_ids.filtered(
            lambda a: a.activity_type_id == act_type and a.active
        )
        self.assertFalse(orphan_acts)

    def test_cron_falls_back_when_salesperson_is_archived(self):
        stale_dt = fields.Datetime.now() - timedelta(days=9)
        archived_salesman = self.env['res.users'].create({
            'name': 'Archived Salesman',
            'login': 'est_archived_salesman',
            'email': 'archived.salesman@example.com',
            'group_ids': [(6, 0, [
                self.env.ref('base.group_user').id,
                self.env.ref('sales_team.group_sale_salesman').id,
            ])],
        })
        lead = self._create_valued_opportunity(
            'Archived Owner Stale Deal',
            60_000_000.0,
            user_id=archived_salesman.id,
            team_id=self.team_a.id,
        )
        archived_salesman.action_archive()
        self._set_lead_write_date(lead, stale_dt)

        self.env['crm.lead']._cron_flag_stale_high_value_deals()

        act_type = self.env.ref('crm_deal_estimation.mail_activity_type_stale_deal')
        acts = lead.activity_ids.filtered(
            lambda a: a.activity_type_id == act_type and a.active
        )
        self.assertEqual(len(acts), 1)
        self.assertEqual(acts.user_id, self.user_sales_manager)
