from odoo import _, http
from odoo.exceptions import AccessError, MissingError
from odoo.http import request

from odoo.addons.portal.controllers.portal import CustomerPortal, pager as portal_pager


class CrmEstimationPortal(CustomerPortal):

    def _prepare_estimations_domain(self, partner):
        """Return strictly isolated domain for customer portal estimations."""
        return [
            ('type', '=', 'opportunity'),
            ('active', '=', True),
            ('estimation_line_ids', '!=', False),
            ('partner_id.commercial_partner_id', '=', partner.commercial_partner_id.id),
        ]

    def _prepare_home_portal_values(self, counters):
        values = super()._prepare_home_portal_values(counters)
        if 'estimation_count' in counters:
            Lead = request.env['crm.lead']
            partner = request.env.user.partner_id
            values['estimation_count'] = (
                Lead.search_count(self._prepare_estimations_domain(partner))
                if Lead.has_access('read')
                else 0
            )
        return values

    def _get_estimation_searchbar_sortings(self):
        return {
            'amount': {'label': _('Highest Amount'), 'order': 'total_estimation_amount desc, id desc'},
            'code': {'label': _('Reference'), 'order': 'estimation_code desc, id desc'},
            'date': {'label': _('Recently Updated'), 'order': 'write_date desc, id desc'},
        }

    def _get_authorized_portal_estimation(self, lead_id):
        """Verify record existence, ORM read access, and commercial partner ownership."""
        lead = request.env['crm.lead'].browse(lead_id)
        if not lead.sudo().exists():
            raise MissingError(_("This estimation does not exist."))
        lead.check_access('read')
        if request.env.user.share:
            partner = request.env.user.partner_id
            allowed_commercial = partner.commercial_partner_id
            if (
                lead.type != 'opportunity'
                or not lead.active
                or not lead.estimation_line_ids
                or lead.partner_id.commercial_partner_id != allowed_commercial
            ):
                raise AccessError(_("You do not have access to this estimation."))
        return lead

    @http.route(
        ['/my/estimations', '/my/estimations/page/<int:page>'],
        type='http',
        auth='user',
        website=True,
    )
    def portal_my_estimations(self, page=1, sortby=None, **kw):
        values = self._prepare_portal_layout_values()
        Lead = request.env['crm.lead']
        partner = request.env.user.partner_id
        domain = self._prepare_estimations_domain(partner)

        searchbar_sortings = self._get_estimation_searchbar_sortings()
        if sortby not in searchbar_sortings:
            sortby = 'amount'
        sort_order = searchbar_sortings[sortby]['order']

        if Lead.has_access('read'):
            agg = Lead._read_group(
                domain,
                [],
                ['__count', 'total_estimation_amount:sum'],
            )
            estimation_count = agg[0][0] if agg else 0
            total_estimation_value = (agg[0][1] or 0.0) if agg else 0.0
            high_value_count = Lead.search_count(
                domain + [('is_high_value_deal', '=', True)]
            )
        else:
            estimation_count = 0
            total_estimation_value = 0.0
            high_value_count = 0

        pager = portal_pager(
            url='/my/estimations',
            total=estimation_count,
            page=page,
            step=self._items_per_page,
            url_args={'sortby': sortby},
        )
        estimations = (
            Lead.search(
                domain,
                order=sort_order,
                limit=self._items_per_page,
                offset=pager['offset'],
            )
            if Lead.has_access('read')
            else Lead
        )

        values.update({
            'estimations': estimations,
            'estimation_count': estimation_count,
            'high_value_count': high_value_count,
            'total_estimation_value': total_estimation_value,
            'summary_currency': request.env.company.currency_id,
            'page_name': 'estimations',
            'pager': pager,
            'default_url': '/my/estimations',
            'searchbar_sortings': searchbar_sortings,
            'sortby': sortby,
        })
        return request.render('crm_deal_estimation.portal_my_estimations', values)

    @http.route(
        ['/my/estimations/<int:lead_id>'],
        type='http',
        auth='user',
        website=True,
    )
    def portal_estimation_detail(
        self,
        lead_id,
        report_type=None,
        download=False,
        **kw,
    ):
        try:
            lead = self._get_authorized_portal_estimation(lead_id)
        except (AccessError, MissingError):
            return request.redirect('/my/estimations')

        if report_type in ('html', 'pdf', 'text'):
            return self._show_report(
                model=lead.sudo(),
                report_type=report_type,
                report_ref='crm_deal_estimation.action_report_deal_estimation',
                download=download,
            )

        lead_sudo = lead.sudo()
        values = self._prepare_portal_layout_values()
        values.update({
            'estimation': lead,
            'salesperson_name': lead_sudo.user_id.name or '',
            'res_company': lead_sudo.company_id or request.env.company,
            'page_name': 'estimation_detail',
        })
        return request.render('crm_deal_estimation.portal_estimation_detail', values)
