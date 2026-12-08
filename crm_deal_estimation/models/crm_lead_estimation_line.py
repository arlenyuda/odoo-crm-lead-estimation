from odoo import _, api, fields, models

DEFAULT_CATEGORY_UNIT_PRICES = {
    'service': 5_000_000.0,
    'hardware': 15_000_000.0,
    'license': 2_500_000.0,
}

CATEGORY_PRICE_PARAM_KEYS = {
    'service': 'crm_deal_estimation.default_price_service',
    'hardware': 'crm_deal_estimation.default_price_hardware',
    'license': 'crm_deal_estimation.default_price_license',
}

DISCOUNT_WARNING_THRESHOLD = 30.0
DISCOUNT_WARNING_THRESHOLD_PARAM = 'crm_deal_estimation.discount_warning_threshold'


class CrmLeadEstimationLine(models.Model):
    _name = 'crm.lead.estimation.line'
    _description = 'CRM Lead Estimation Line'
    _order = 'id asc'

    lead_id = fields.Many2one(
        comodel_name='crm.lead',
        string='Opportunity',
        required=True,
        ondelete='cascade',
        index=True,
    )
    company_id = fields.Many2one(
        comodel_name='res.company',
        related='lead_id.company_id',
        string='Company',
        store=True,
        index=True,
        readonly=True,
    )
    currency_id = fields.Many2one(
        comodel_name='res.currency',
        related='lead_id.company_currency',
        string='Currency',
        readonly=True,
    )
    name = fields.Char(string='Description', required=True)
    category = fields.Selection(
        selection=[
            ('service', 'Service'),
            ('hardware', 'Hardware'),
            ('license', 'License'),
        ],
        string='Category',
        required=True,
        default='service',
    )
    quantity = fields.Float(string='Quantity', default=1.0)
    unit_price = fields.Monetary(
        string='Unit Price',
        currency_field='currency_id',
        default=0.0,
    )
    discount = fields.Float(string='Discount (%)', default=0.0)
    subtotal = fields.Monetary(
        string='Subtotal',
        currency_field='currency_id',
        compute='_compute_subtotal',
        store=True,
    )

    _check_discount_range = models.Constraint(
        'CHECK(discount >= 0 AND discount <= 100)',
        'Discount percentage must be between 0 and 100.',
    )
    _check_quantity_non_negative = models.Constraint(
        'CHECK(quantity >= 0)',
        'Quantity must be greater than or equal to 0.',
    )
    _check_unit_price_non_negative = models.Constraint(
        'CHECK(unit_price >= 0)',
        'Unit price must be greater than or equal to 0.',
    )

    @api.model
    def _get_default_unit_price(self, category):
        """Return configured default unit price for a category with constant fallback."""
        if category not in DEFAULT_CATEGORY_UNIT_PRICES:
            return 0.0
        param_key = CATEGORY_PRICE_PARAM_KEYS[category]
        raw_value = self.env['ir.config_parameter'].sudo().get_param(param_key)
        if raw_value not in (False, None, ''):
            try:
                return float(raw_value)
            except (TypeError, ValueError):
                pass
        return DEFAULT_CATEGORY_UNIT_PRICES[category]

    @api.model
    def _get_discount_warning_threshold(self):
        """Return configured discount warning threshold (%) with constant fallback."""
        raw_value = self.env['ir.config_parameter'].sudo().get_param(
            DISCOUNT_WARNING_THRESHOLD_PARAM
        )
        if raw_value not in (False, None, ''):
            try:
                return float(raw_value)
            except (TypeError, ValueError):
                pass
        return DISCOUNT_WARNING_THRESHOLD

    @api.depends('quantity', 'unit_price', 'discount', 'currency_id')
    def _compute_subtotal(self):
        for line in self:
            raw_subtotal = (
                (line.quantity or 0.0)
                * (line.unit_price or 0.0)
                * (1.0 - (line.discount or 0.0) / 100.0)
            )
            currency = line.currency_id or line.env.company.currency_id
            line.subtotal = currency.round(raw_subtotal) if currency else raw_subtotal

    @api.onchange('category')
    def _onchange_category(self):
        if self.category:
            self.unit_price = self._get_default_unit_price(self.category)
            self.discount = 0.0

    @api.onchange('discount')
    def _onchange_discount(self):
        threshold = self._get_discount_warning_threshold()
        if (self.discount or 0.0) > threshold:
            return {
                'warning': {
                    'title': _("High Discount Warning"),
                    'message': _(
                        "Discount (%(discount).1f%%) exceeds %(threshold).1f%%. "
                        "Please confirm manager approval before finalizing the deal.",
                        discount=self.discount,
                        threshold=threshold,
                    ),
                    'type': 'notification',
                }
            }
        return None

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        lines.mapped('lead_id')._sync_estimation_after_line_change()
        return lines

    def write(self, vals):
        leads_before = self.mapped('lead_id')
        res = super().write(vals)
        affected_leads = leads_before | self.mapped('lead_id')
        affected_leads._sync_estimation_after_line_change()
        return res

    def unlink(self):
        leads = self.mapped('lead_id')
        res = super().unlink()
        existing_leads = leads.exists()
        if existing_leads:
            existing_leads._sync_estimation_after_line_change()
        return res
