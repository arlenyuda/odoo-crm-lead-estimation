/** @odoo-module **/

import { Component, onWillStart, useState } from "@odoo/owl";
import { formatCurrency } from "@web/core/currency";
import { deserializeDateTime, formatDateTime } from "@web/core/l10n/dates";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";

export class CrmEstimationDashboard extends Component {
    static template = "crm_deal_estimation.CrmEstimationDashboard";
    static props = ["*"];

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.state = useState({
            loading: true,
            error: null,
            limit: 20,
            summary: {
                total_count: 0,
                high_value_count: 0,
                total_estimation_amount: 0,
                high_value_total_amount: 0,
                currency_id: false,
                currency_symbol: "",
                currency_position: "after",
                records: [],
            },
        });

        onWillStart(async () => {
            await this.loadSummary();
        });
    }

    async loadSummary() {
        this.state.loading = true;
        this.state.error = null;
        try {
            const summary = await this.orm.call(
                "crm.lead",
                "get_high_priority_pipeline_summary",
                [this.state.limit]
            );
            this.state.summary = summary;
        } catch (err) {
            this.state.error =
                err.data?.message ||
                err.message ||
                _t("Failed to load pipeline estimation summary.");
        } finally {
            this.state.loading = false;
        }
    }

    async onLimitChange(ev) {
        this.state.limit = parseInt(ev.target.value, 10) || 20;
        await this.loadSummary();
    }

    async onRefresh() {
        await this.loadSummary();
    }

    openOpportunity(leadId) {
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "crm.lead",
            res_id: leadId,
            views: [[false, "form"]],
            target: "current",
        });
    }

    formatAmount(amount) {
        const value = amount || 0;
        const currencyId = this.state.summary.currency_id;
        if (currencyId) {
            return formatCurrency(value, currencyId);
        }
        return value.toLocaleString();
    }

    formatReviewedDate(rawDate) {
        if (!rawDate) {
            return _t("Not Reviewed");
        }
        try {
            return formatDateTime(deserializeDateTime(rawDate));
        } catch {
            return rawDate;
        }
    }
}

registry
    .category("actions")
    .add("crm_deal_estimation.dashboard", CrmEstimationDashboard);
