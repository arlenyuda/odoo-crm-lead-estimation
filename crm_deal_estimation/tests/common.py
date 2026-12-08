from odoo.addons.mail.tests.common import mail_new_test_user
from odoo.fields import Command
from odoo.tests.common import TransactionCase


class CrmDealEstimationCommon(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company

        cls.user_salesman_a = mail_new_test_user(
            cls.env,
            login='est_salesman_a',
            name='Estimation Salesman A',
            email='salesman.a@example.com',
            groups='base.group_user,sales_team.group_sale_salesman',
        )
        cls.user_salesman_b = mail_new_test_user(
            cls.env,
            login='est_salesman_b',
            name='Estimation Salesman B',
            email='salesman.b@example.com',
            groups='base.group_user,sales_team.group_sale_salesman',
        )
        cls.user_sales_manager = mail_new_test_user(
            cls.env,
            login='est_sales_manager',
            name='Estimation Sales Manager',
            email='sales.manager@example.com',
            groups='base.group_user,sales_team.group_sale_manager',
        )
        cls.user_sales_manager_no_team = mail_new_test_user(
            cls.env,
            login='est_sales_manager_global',
            name='Estimation Global Manager',
            email='sales.manager.global@example.com',
            groups='base.group_user,sales_team.group_sale_manager',
        )

        cls.team_a = cls.env['crm.team'].create({
            'name': 'Estimation Team A',
            'user_id': cls.user_sales_manager.id,
            'company_id': cls.company.id,
            'crm_team_member_ids': [
                Command.create({'user_id': cls.user_salesman_a.id}),
            ],
        })
        cls.team_b = cls.env['crm.team'].create({
            'name': 'Estimation Team B',
            'company_id': cls.company.id,
            'crm_team_member_ids': [
                Command.create({'user_id': cls.user_salesman_b.id}),
            ],
        })

        cls.stage_new = cls.env['crm.stage'].create({
            'name': 'Est New',
            'sequence': 1,
            'is_won': False,
            'is_review_stage': False,
        })
        cls.stage_qualified = cls.env['crm.stage'].create({
            'name': 'Est Qualified',
            'sequence': 2,
            'is_won': False,
            'is_review_stage': False,
        })
        cls.stage_review = cls.env['crm.stage'].create({
            'name': 'Est Review Proposition',
            'sequence': 3,
            'is_won': False,
            'is_review_stage': True,
        })
        cls.stage_won = cls.env['crm.stage'].create({
            'name': 'Est Won',
            'sequence': 70,
            'is_won': True,
            'is_review_stage': False,
        })

        cls.partner_company_a = cls.env['res.partner'].create({
            'name': 'Alpha Corp',
            'is_company': True,
            'email': 'info@alpha.example.com',
        })
        cls.partner_contact_a1 = cls.env['res.partner'].create({
            'name': 'Alice Alpha',
            'parent_id': cls.partner_company_a.id,
            'email': 'alice@alpha.example.com',
        })
        cls.partner_contact_a2 = cls.env['res.partner'].create({
            'name': 'Alan Alpha',
            'parent_id': cls.partner_company_a.id,
            'email': 'alan@alpha.example.com',
        })
        cls.partner_company_b = cls.env['res.partner'].create({
            'name': 'Beta Corp',
            'is_company': True,
            'email': 'info@beta.example.com',
        })

    def _create_opportunity(self, name='Test Opportunity', lines=None, **extra_vals):
        vals = {
            'name': name,
            'type': 'opportunity',
            'user_id': self.user_salesman_a.id,
            'team_id': self.team_a.id,
            'partner_id': self.partner_company_a.id,
            'stage_id': self.stage_new.id,
            'probability': 40.0,
        }
        if lines is not None:
            vals['estimation_line_ids'] = [Command.create(line) for line in lines]
        vals.update(extra_vals)
        return self.env['crm.lead'].create(vals)
