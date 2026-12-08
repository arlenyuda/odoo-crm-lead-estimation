import logging
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

DEFAULT_HIGH_VALUE_THRESHOLD = 50_000_000.0
HIGH_VALUE_THRESHOLD_PARAM = 'crm_deal_estimation.high_value_threshold'
ESTIMATION_SEQUENCE_CODE = 'crm.lead.estimation'
STALE_DEAL_DAYS = 7
STALE_ACTIVITY_TYPE_XMLID = 'crm_deal_estimation.mail_activity_type_stale_deal'
DEFAULT_SUMMARY_LIMIT = 20
MAX_SUMMARY_LIMIT = 500
SUMMARY_READ_FIELDS = [
    'name',
    'estimation_code',
    'partner_id',
    'stage_id',
    'total_estimation_amount',
    'last_reviewed_date',
]


class CrmLead(models.Model):
    _inherit = 'crm.lead'

    estimation_code = fields.Char(
        string='Estimation Reference',
        readonly=True,
        copy=False,
        default='New',
        index=True,
    )
    estimation_line_ids = fields.One2many(
        comodel_name='crm.lead.estimation.line',
        inverse_name='lead_id',
        string='Estimation Lines',
    )
    total_estimation_amount = fields.Monetary(
        string='Total Estimation Amount',
        currency_field='company_currency',
        compute='_compute_total_estimation_amount',
        store=True,
    )
    is_high_value_deal = fields.Boolean(
        string='High-Value Deal',
        compute='_compute_is_high_value_deal',
        store=True,
        index=True,
    )
    last_reviewed_date = fields.Datetime(
        string='Last Reviewed Date',
        copy=False,
        tracking=True,
    )

    @api.model
    def _get_high_value_threshold(self):
        """Return configured high-value deal threshold with constant fallback."""
        raw_value = self.env['ir.config_parameter'].sudo().get_param(
            HIGH_VALUE_THRESHOLD_PARAM
        )
        if raw_value not in (False, None, ''):
            try:
                return float(raw_value)
            except (TypeError, ValueError):
                pass
        return DEFAULT_HIGH_VALUE_THRESHOLD

    @api.depends('estimation_line_ids.subtotal')
    def _compute_total_estimation_amount(self):
        for lead in self:
            lead.total_estimation_amount = sum(
                lead.estimation_line_ids.mapped('subtotal')
            )

    @api.depends('total_estimation_amount')
    def _compute_is_high_value_deal(self):
        threshold = self._get_high_value_threshold()
        for lead in self:
            lead.is_high_value_deal = (lead.total_estimation_amount or 0.0) >= threshold

    @staticmethod
    def _has_estimation_line_commands(vals):
        """Return True if vals contains commands that add/link estimation lines."""
        commands = vals.get('estimation_line_ids')
        if not commands:
            return False
        for cmd in commands:
            if not isinstance(cmd, (list, tuple)) or not cmd:
                continue
            if cmd[0] in (0, 4):
                return True
            if cmd[0] == 6 and len(cmd) >= 3 and cmd[2]:
                return True
        return False

    def _next_estimation_code(self):
        return (
            self.env['ir.sequence'].next_by_code(ESTIMATION_SEQUENCE_CODE)
            or 'New'
        )

    def _sync_estimation_after_line_change(self):
        """Ensure estimation_code and expected_revenue stay synced after line changes."""
        for lead in self:
            updates = {}
            if lead.estimation_line_ids and (not lead.estimation_code or lead.estimation_code == 'New'):
                updates['estimation_code'] = lead._next_estimation_code()
            if lead.expected_revenue != lead.total_estimation_amount:
                updates['expected_revenue'] = lead.total_estimation_amount
            if updates:
                lead.write(updates)

    def _check_high_value_won_requirements(self):
        """Block marking high-value opportunities as Won without lines & review date."""
        for lead in self:
            if not lead.is_high_value_deal:
                continue
            if not lead.estimation_line_ids:
                raise UserError(
                    _(
                        "High-value opportunity '%(name)s' must have at least one "
                        "estimation line before it can be marked as Won.",
                        name=lead.name,
                    )
                )
            if not lead.last_reviewed_date:
                raise UserError(
                    _(
                        "High-value opportunity '%(name)s' must have Last Reviewed Date "
                        "recorded before it can be marked as Won.",
                        name=lead.name,
                    )
                )

    @api.model_create_multi
    def create(self, vals_list):
        prepared_vals_list = []
        for vals in vals_list:
            vals_copy = dict(vals)
            if (
                vals_copy.get('estimation_code', 'New') == 'New'
                and self._has_estimation_line_commands(vals_copy)
            ):
                vals_copy['estimation_code'] = self._next_estimation_code()
            prepared_vals_list.append(vals_copy)

        leads = super().create(prepared_vals_list)

        leads_with_lines = leads.filtered('estimation_line_ids')
        if leads_with_lines:
            leads_with_lines._sync_estimation_after_line_change()

        won_leads = leads.filtered(lambda lead: lead.won_status == 'won' or lead.stage_id.is_won)
        if won_leads:
            won_leads._check_high_value_won_requirements()

        return leads

    def write(self, vals):
        stage_changing = 'stage_id' in vals and bool(vals.get('stage_id'))
        status_changing = any(
            field_name in vals for field_name in ('stage_id', 'probability', 'active')
        )
        old_stage_ids = {}
        was_won_map = {}
        target_stage = self.env['crm.stage']
        if stage_changing:
            target_stage = self.env['crm.stage'].browse(vals['stage_id'])
            for lead in self:
                old_stage_ids[lead.id] = lead.stage_id.id
        if status_changing:
            for lead in self:
                was_won_map[lead.id] = lead.won_status == 'won'

        line_changing = 'estimation_line_ids' in vals
        res = super().write(vals)

        if (
            stage_changing
            and target_stage.is_review_stage
            and not target_stage.is_won
            and 'last_reviewed_date' not in vals
        ):
            moved_leads = self.filtered(
                lambda lead: old_stage_ids.get(lead.id) != target_stage.id
            )
            if moved_leads:
                moved_leads.write({
                    'last_reviewed_date': fields.Datetime.now(),
                })

        if line_changing:
            self._sync_estimation_after_line_change()

        if status_changing:
            entering_won = self.filtered(
                lambda lead: not was_won_map.get(lead.id)
                and (lead.won_status == 'won' or (stage_changing and target_stage.is_won))
            )
            if entering_won:
                entering_won._check_high_value_won_requirements()

        return res

    def action_set_won(self):
        self._check_high_value_won_requirements()
        return super().action_set_won()

    def action_mark_reviewed(self):
        """Record manual deal estimation review timestamp."""
        now = fields.Datetime.now()
        self.write({'last_reviewed_date': now})
        for lead in self:
            lead.message_post(body=_("Deal estimation marked as reviewed."))
        return True

    @api.model
    def _get_pipeline_summary_base_domain(self):
        """Return active non-Won opportunity domain scoped to current user or manager team."""
        domain = [
            ('type', '=', 'opportunity'),
            ('active', '=', True),
            ('probability', '>', 0),
            ('won_status', '=', 'pending'),
        ]
        user = self.env.user
        if user.has_group('sales_team.group_sale_manager'):
            teams = self.env['crm.team'].search([
                '|',
                ('user_id', '=', user.id),
                ('member_ids', 'in', [user.id]),
            ])
            if teams:
                domain += ['|', ('user_id', '=', user.id), ('team_id', 'in', teams.ids)]
        else:
            domain += [('user_id', '=', user.id)]
        return domain

    @api.model
    def get_high_priority_pipeline_summary(self, limit=20):
        """Return aggregated metrics and top high-value active opportunities without N+1 queries.

        Monetary totals are aggregated directly in SQL and formatted in
        ``self.env.company.currency_id`` to maintain constant query cost
        without per-record currency conversion across heterogeneous multi-company scopes.
        """
        try:
            parsed_limit = int(limit) if limit is not None else DEFAULT_SUMMARY_LIMIT
        except (TypeError, ValueError):
            parsed_limit = DEFAULT_SUMMARY_LIMIT
        safe_limit = min(max(parsed_limit, 1), MAX_SUMMARY_LIMIT)

        base_domain = self._get_pipeline_summary_base_domain()
        high_value_domain = base_domain + [('is_high_value_deal', '=', True)]

        high_value_count = self.search_count(high_value_domain)

        grouped_totals = self._read_group(
            base_domain,
            ['is_high_value_deal'],
            ['__count', 'total_estimation_amount:sum'],
        )
        total_count = 0
        total_estimation_amount = 0.0
        high_value_total_amount = 0.0
        for is_high_value, count, amount_sum in grouped_totals:
            total_count += count
            amount = amount_sum or 0.0
            total_estimation_amount += amount
            if is_high_value:
                high_value_total_amount += amount

        records = self.search_read(
            domain=high_value_domain,
            fields=SUMMARY_READ_FIELDS,
            order='total_estimation_amount desc',
            limit=safe_limit,
        )

        currency = self.env.company.currency_id
        return {
            'total_count': total_count,
            'high_value_count': high_value_count,
            'total_estimation_amount': total_estimation_amount,
            'high_value_total_amount': high_value_total_amount,
            'currency_id': currency.id,
            'currency_symbol': currency.symbol,
            'currency_position': currency.position,
            'limit': safe_limit,
            'records': records,
        }

    @api.model
    def _cron_flag_stale_high_value_deals(self):
        """Schedule follow-up activities for stale high-value deals without duplication."""
        cutoff = fields.Datetime.now() - timedelta(days=STALE_DEAL_DAYS)
        stale_domain = [
            ('type', '=', 'opportunity'),
            ('active', '=', True),
            ('won_status', '=', 'pending'),
            ('is_high_value_deal', '=', True),
            ('write_date', '<', cutoff),
            '|',
            ('last_reviewed_date', '=', False),
            ('last_reviewed_date', '<', cutoff),
        ]
        stale_leads = self.search(stale_domain)
        if not stale_leads:
            return 0

        activity_type = self.env.ref(
            STALE_ACTIVITY_TYPE_XMLID,
            raise_if_not_found=False,
        )
        use_custom_type = bool(activity_type and activity_type.active)
        act_type_xmlid = (
            STALE_ACTIVITY_TYPE_XMLID
            if use_custom_type
            else 'mail.mail_activity_data_todo'
        )
        resolved_type_id = (
            activity_type.id
            if use_custom_type
            else self.env['ir.model.data']._xmlid_to_res_id(
                act_type_xmlid,
                raise_if_not_found=False,
            )
        )

        existing_domain = [
            ('res_model', '=', self._name),
            ('res_id', 'in', stale_leads.ids),
            ('active', '=', True),
        ]
        if resolved_type_id:
            existing_domain.append(('activity_type_id', '=', resolved_type_id))

        existing_res_ids = set(
            self.env['mail.activity'].search(existing_domain).mapped('res_id')
        )

        scheduled_count = 0
        summary = _("Follow up stale high-value opportunity")
        for lead in stale_leads:
            if lead.id in existing_res_ids:
                continue
            assignee = (
                lead.user_id
                if lead.user_id.active
                else (
                    lead.team_id.user_id
                    if lead.team_id.user_id.active
                    else self.env['res.users']
                )
            )
            if not assignee:
                _logger.warning(
                    "Skipping stale high-value deal reminder for lead %s (%s): no active salesperson or team leader assigned.",
                    lead.id,
                    lead.name,
                )
                continue
            note = _(
                "High-value opportunity '%(name)s' (%(code)s) has not been updated or reviewed "
                "for more than %(days)d days. Please review and follow up today.",
                name=lead.name,
                code=lead.estimation_code,
                days=STALE_DEAL_DAYS,
            )
            lead.activity_schedule(
                act_type_xmlid=act_type_xmlid,
                date_deadline=fields.Date.context_today(assignee),
                summary=summary,
                note=note,
                user_id=assignee.id,
            )
            scheduled_count += 1

        return scheduled_count

    def _get_report_base_filename(self):
        self.ensure_one()
        code = self.estimation_code if self.estimation_code and self.estimation_code != 'New' else self.id
        return f"Deal_Estimation_{code}"
