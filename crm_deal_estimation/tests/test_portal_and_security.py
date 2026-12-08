import json

from odoo.exceptions import AccessError
from odoo.fields import Command
from odoo.tests import HttpCase, tagged

from .common import CrmDealEstimationCommon


@tagged('post_install', '-at_install')
class TestPortalSecurityRules(CrmDealEstimationCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        portal_group = cls.env.ref('base.group_portal')
        cls.portal_user_a1 = cls.env['res.users'].create({
            'name': 'Portal Alice',
            'login': 'est_portal_alice_sec',
            'password': 'est_portal_alice_sec',
            'partner_id': cls.partner_contact_a1.id,
            'group_ids': [Command.set([portal_group.id])],
        })
        cls.portal_user_b = cls.env['res.users'].create({
            'name': 'Portal Beta',
            'login': 'est_portal_beta_sec',
            'password': 'est_portal_beta_sec',
            'partner_id': cls.partner_company_b.id,
            'group_ids': [Command.set([portal_group.id])],
        })

    def test_portal_ir_rule_isolates_by_commercial_partner_and_readonly(self):
        deal_parent_a = self._create_opportunity(
            name='Alpha Parent Deal',
            partner_id=self.partner_company_a.id,
            lines=[
                {
                    'name': 'Alpha Core Service',
                    'category': 'service',
                    'quantity': 2.0,
                    'unit_price': 10_000_000.0,
                },
            ],
        )
        deal_sibling_a2 = self._create_opportunity(
            name='Alpha Sibling Deal',
            partner_id=self.partner_contact_a2.id,
            lines=[
                {
                    'name': 'Alpha License',
                    'category': 'license',
                    'quantity': 3.0,
                    'unit_price': 2_500_000.0,
                },
            ],
        )
        deal_a_no_lines = self._create_opportunity(
            name='Alpha Without Estimation Lines',
            partner_id=self.partner_contact_a1.id,
        )
        deal_company_b = self._create_opportunity(
            name='Beta Secret Deal',
            partner_id=self.partner_company_b.id,
            lines=[
                {
                    'name': 'Beta Confidential Hardware',
                    'category': 'hardware',
                    'quantity': 5.0,
                    'unit_price': 15_000_000.0,
                },
            ],
        )

        LeadPortalA = self.env['crm.lead'].with_user(self.portal_user_a1)
        visible_leads = LeadPortalA.search([
            ('id', 'in', [
                deal_parent_a.id,
                deal_sibling_a2.id,
                deal_a_no_lines.id,
                deal_company_b.id,
            ]),
        ])
        self.assertEqual(set(visible_leads.ids), {deal_parent_a.id, deal_sibling_a2.id})

        # Reading stage name and line items must succeed without AccessError
        self.assertTrue(deal_parent_a.with_user(self.portal_user_a1).stage_id.name)
        self.assertEqual(
            len(deal_parent_a.with_user(self.portal_user_a1).estimation_line_ids),
            1,
        )

        # Cross-company read and no-lines read must fail with AccessError
        with self.assertRaises(AccessError):
            deal_company_b.with_user(self.portal_user_a1).read(['name', 'total_estimation_amount'])
        with self.assertRaises(AccessError):
            deal_a_no_lines.with_user(self.portal_user_a1).read(['name'])

        # Portal users must be strictly read-only
        with self.assertRaises(AccessError):
            deal_parent_a.with_user(self.portal_user_a1).write({'name': 'Tampered'})
        with self.assertRaises(AccessError):
            deal_parent_a.estimation_line_ids.with_user(self.portal_user_a1).write({'quantity': 99.0})
        with self.assertRaises(AccessError):
            self.env['crm.lead.estimation.line'].with_user(self.portal_user_a1).create({
                'lead_id': deal_parent_a.id,
                'name': 'Injected Line',
                'category': 'service',
            })

    def test_internal_salesperson_line_isolation_by_ir_rule(self):
        deal_b = self._create_opportunity(
            name='Salesman B Private Deal',
            user_id=self.user_salesman_b.id,
            team_id=self.team_b.id,
            lines=[
                {
                    'name': 'Private Line B',
                    'category': 'service',
                    'quantity': 1.0,
                    'unit_price': 10_000_000.0,
                },
            ],
        )
        line_b = deal_b.estimation_line_ids

        LineSalesmanA = self.env['crm.lead.estimation.line'].with_user(self.user_salesman_a)
        self.assertFalse(LineSalesmanA.search([('id', '=', line_b.id)]))
        with self.assertRaises(AccessError):
            line_b.with_user(self.user_salesman_a).read(['name'])
        with self.assertRaises(AccessError):
            line_b.with_user(self.user_salesman_a).write({'name': 'Tampered'})

        # Sales manager can still read and update team/all lines
        self.assertEqual(
            line_b.with_user(self.user_sales_manager).name,
            'Private Line B',
        )
        line_b.with_user(self.user_sales_manager).write({'name': 'Reviewed Line B'})
        self.assertEqual(line_b.name, 'Reviewed Line B')

    def test_portal_excludes_child_subsidiary_company_deals(self):
        sub_company = self.env['res.partner'].create({
            'name': 'Alpha Subsidiary Co',
            'is_company': True,
            'parent_id': self.partner_company_a.id,
            'email': 'sub@alpha.example.com',
        })
        deal_sub = self._create_opportunity(
            name='Alpha Sub Separate Legal Entity Deal',
            partner_id=sub_company.id,
            lines=[
                {
                    'name': 'Subsidiary License',
                    'category': 'license',
                    'quantity': 1.0,
                    'unit_price': 20_000_000.0,
                },
            ],
        )

        LeadPortalA = self.env['crm.lead'].with_user(self.portal_user_a1)
        self.assertFalse(LeadPortalA.search([('id', '=', deal_sub.id)]))
        with self.assertRaises(AccessError):
            deal_sub.with_user(self.portal_user_a1).read(['name'])


@tagged('post_install', '-at_install')
class TestDashboardActionAndAssets(CrmDealEstimationCommon):

    def test_dashboard_client_action_and_menu_exist(self):
        action = self.env.ref('crm_deal_estimation.action_crm_estimation_dashboard')
        self.assertEqual(action._name, 'ir.actions.client')
        self.assertEqual(action.tag, 'crm_deal_estimation.dashboard')

        menu = self.env.ref('crm_deal_estimation.menu_crm_estimation_dashboard')
        self.assertEqual(menu.parent_id, self.env.ref('crm.crm_menu_root'))
        self.assertEqual(menu.action, action)


@tagged('post_install', '-at_install')
class TestPortalHttpRoutes(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        portal_group = cls.env.ref('base.group_portal')
        cls.stage_new = cls.env['crm.stage'].create({
            'name': 'Portal Stage New',
            'sequence': 1,
            'is_won': False,
        })
        cls.partner_a = cls.env['res.partner'].create({
            'name': 'Portal Co A',
            'is_company': True,
            'email': 'co.a@example.com',
        })
        cls.contact_a = cls.env['res.partner'].create({
            'name': 'Portal Contact A',
            'parent_id': cls.partner_a.id,
            'email': 'contact.a@example.com',
        })
        cls.partner_b = cls.env['res.partner'].create({
            'name': 'Portal Co B',
            'is_company': True,
            'email': 'co.b@example.com',
        })
        cls.portal_user_a = cls.env['res.users'].create({
            'name': 'Portal Contact A',
            'login': 'est_portal_http_a',
            'password': 'est_portal_http_a',
            'partner_id': cls.contact_a.id,
            'group_ids': [Command.set([portal_group.id])],
        })
        cls.deal_a = cls.env['crm.lead'].create({
            'name': 'Portal Alpha Deal',
            'type': 'opportunity',
            'partner_id': cls.partner_a.id,
            'stage_id': cls.stage_new.id,
            'description': '<p>INTERNAL_SECRET_NOTE_ALPHA</p>',
            'estimation_line_ids': [
                Command.create({
                    'name': 'Cloud Migration Service',
                    'category': 'service',
                    'quantity': 2.0,
                    'unit_price': 30_000_000.0,
                }),
            ],
        })
        cls.deal_b = cls.env['crm.lead'].create({
            'name': 'Portal Beta Deal',
            'type': 'opportunity',
            'partner_id': cls.partner_b.id,
            'stage_id': cls.stage_new.id,
            'estimation_line_ids': [
                Command.create({
                    'name': 'Beta Private Hardware',
                    'category': 'hardware',
                    'quantity': 4.0,
                    'unit_price': 15_000_000.0,
                }),
            ],
        })

    def test_portal_home_counter_list_detail_isolation_and_pdf(self):
        self.authenticate('est_portal_http_a', 'est_portal_http_a')

        # 1. /my/home includes portal counter placeholder
        resp_home = self.url_open('/my/home')
        self.assertEqual(resp_home.status_code, 200, resp_home.text[:500])
        self.assertIn('estimation_count', resp_home.text)

        # 2. /my/counters JSON-RPC returns exact count for Company A only
        resp_counters = self.url_open(
            '/my/counters',
            data=json.dumps({
                'jsonrpc': '2.0',
                'method': 'call',
                'params': {'counters': ['estimation_count']},
                'id': 1,
            }),
            headers={'Content-Type': 'application/json'},
        )
        self.assertEqual(resp_counters.status_code, 200)
        counter_payload = resp_counters.json()
        self.assertEqual(counter_payload['result']['estimation_count'], 1)

        # 3. /my/estimations lists Company A deal, hides Company B & internal notes
        resp_list = self.url_open('/my/estimations')
        self.assertEqual(resp_list.status_code, 200)
        self.assertIn(self.deal_a.estimation_code, resp_list.text)
        self.assertIn('Portal Alpha Deal', resp_list.text)
        self.assertNotIn(self.deal_b.estimation_code, resp_list.text)
        self.assertNotIn('Portal Beta Deal', resp_list.text)

        # 4. /my/estimations/<own_id> renders line items without internal notes
        resp_detail = self.url_open(f'/my/estimations/{self.deal_a.id}')
        self.assertEqual(resp_detail.status_code, 200)
        self.assertIn('Cloud Migration Service', resp_detail.text)
        self.assertNotIn('INTERNAL_SECRET_NOTE_ALPHA', resp_detail.text)

        # 5. Cross-company IDOR attempt (with or without bogus access_token) redirects cleanly
        resp_idor = self.url_open(
            f'/my/estimations/{self.deal_b.id}',
            allow_redirects=False,
        )
        self.assertIn(resp_idor.status_code, (302, 303))
        self.assertNotIn('Beta Private Hardware', resp_idor.text)

        resp_idor_token = self.url_open(
            f'/my/estimations/{self.deal_b.id}?access_token=bogus-token',
            allow_redirects=False,
        )
        self.assertIn(resp_idor_token.status_code, (302, 303))

        # 6. PDF download endpoint returns attachment headers and safe rendered content
        resp_pdf = self.url_open(
            f'/my/estimations/{self.deal_a.id}?report_type=pdf&download=true'
        )
        self.assertEqual(resp_pdf.status_code, 200)
        self.assertIn('application/pdf', resp_pdf.headers.get('Content-Type', ''))
        disposition = resp_pdf.headers.get('Content-Disposition', '')
        self.assertIn('attachment', disposition)
        self.assertIn('.pdf', disposition)
        # In Odoo test mode _render_qweb_pdf falls back to HTML bytes unless force_report_rendering=True
        if not resp_pdf.content.startswith(b'%PDF'):
            self.assertIn(b'Cloud Migration Service', resp_pdf.content)
            self.assertNotIn(b'INTERNAL_SECRET_NOTE_ALPHA', resp_pdf.content)

        # 7. Cross-company PDF download attempt must also be denied
        resp_pdf_idor = self.url_open(
            f'/my/estimations/{self.deal_b.id}?report_type=pdf&download=true',
            allow_redirects=False,
        )
        self.assertIn(resp_pdf_idor.status_code, (302, 303))
        self.assertNotIn('application/pdf', resp_pdf_idor.headers.get('Content-Type', ''))
