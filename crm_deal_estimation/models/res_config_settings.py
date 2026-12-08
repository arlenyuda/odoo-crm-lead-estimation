from odoo import _, fields, models
from odoo.exceptions import ValidationError

from .crm_lead import DEFAULT_HIGH_VALUE_THRESHOLD, HIGH_VALUE_THRESHOLD_PARAM
from .crm_lead_estimation_line import (
    CATEGORY_PRICE_PARAM_KEYS,
    DEFAULT_CATEGORY_UNIT_PRICES,
    DISCOUNT_WARNING_THRESHOLD,
    DISCOUNT_WARNING_THRESHOLD_PARAM,
)


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    high_value_deal_threshold = fields.Float(
        string='High-Value Deal Threshold',
        default=DEFAULT_HIGH_VALUE_THRESHOLD,
        config_parameter=HIGH_VALUE_THRESHOLD_PARAM,
    )
    estimation_discount_warning_threshold = fields.Float(
        string='Discount Warning Threshold (%)',
        default=DISCOUNT_WARNING_THRESHOLD,
        config_parameter=DISCOUNT_WARNING_THRESHOLD_PARAM,
    )
    estimation_default_price_service = fields.Float(
        string='Default Service Unit Price',
        default=DEFAULT_CATEGORY_UNIT_PRICES['service'],
        config_parameter=CATEGORY_PRICE_PARAM_KEYS['service'],
    )
    estimation_default_price_hardware = fields.Float(
        string='Default Hardware Unit Price',
        default=DEFAULT_CATEGORY_UNIT_PRICES['hardware'],
        config_parameter=CATEGORY_PRICE_PARAM_KEYS['hardware'],
    )
    estimation_default_price_license = fields.Float(
        string='Default License Unit Price',
        default=DEFAULT_CATEGORY_UNIT_PRICES['license'],
        config_parameter=CATEGORY_PRICE_PARAM_KEYS['license'],
    )

    def _validate_deal_estimation_settings(self):
        for setting in self:
            numeric_fields = (
                ('high_value_deal_threshold', _("High-Value Deal Threshold")),
                ('estimation_default_price_service', _("Default Service Unit Price")),
                ('estimation_default_price_hardware', _("Default Hardware Unit Price")),
                ('estimation_default_price_license', _("Default License Unit Price")),
            )
            for field_name, label in numeric_fields:
                if (setting[field_name] or 0.0) < 0.0:
                    raise ValidationError(
                        _("%(label)s cannot be negative.", label=label)
                    )
            discount_threshold = setting.estimation_discount_warning_threshold or 0.0
            if discount_threshold < 0.0 or discount_threshold > 100.0:
                raise ValidationError(
                    _("Discount Warning Threshold (%) must be between 0 and 100.")
                )

    def set_values(self):
        self._validate_deal_estimation_settings()
        old_threshold = self.env['crm.lead']._get_high_value_threshold()
        super().set_values()
        new_threshold = self.env['crm.lead']._get_high_value_threshold()
        if new_threshold != old_threshold:
            affected_leads = self.env['crm.lead'].sudo().with_context(
                active_test=False
            ).search([
                '|',
                '&', ('is_high_value_deal', '=', True), ('total_estimation_amount', '<', new_threshold),
                '&', ('is_high_value_deal', '=', False), ('total_estimation_amount', '>=', new_threshold),
            ])
            if affected_leads:
                affected_leads._compute_is_high_value_deal()
