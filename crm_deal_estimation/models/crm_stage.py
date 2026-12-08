from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class CrmStage(models.Model):
    _inherit = 'crm.stage'

    is_review_stage = fields.Boolean(
        string='Review Stage',
        default=False,
        help='Automatically records Last Reviewed Date when an opportunity enters this stage.',
    )

    @api.constrains('is_won', 'is_review_stage')
    def _check_review_stage_not_won(self):
        for stage in self:
            if stage.is_won and stage.is_review_stage:
                raise ValidationError(
                    _("A Won stage cannot also be configured as a Review Stage.")
                )
