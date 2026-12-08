{
    'name': 'CRM Deal Estimation',
    'version': '19.0.1.0.0',
    'category': 'Sales/CRM',
    'summary': 'Opportunity deal estimation lines, validation, pipeline summary, cron follow-up, dashboard, and customer portal',
    'author': 'Arlen Yuda',
    'license': 'LGPL-3',
    'depends': [
        'crm',
        'portal',
    ],
    'data': [
        'security/ir.model.access.csv',
        'security/crm_deal_estimation_security.xml',
        'data/ir_sequence_data.xml',
        'data/crm_stage_data.xml',
        'data/mail_activity_type_data.xml',
        'data/ir_cron_data.xml',
        'views/crm_stage_views.xml',
        'views/crm_lead_views.xml',
        'views/res_config_settings_views.xml',
        'views/crm_estimation_dashboard_views.xml',
        'views/portal_templates.xml',
        'report/ir_actions_report.xml',
        'report/crm_deal_estimation_report_templates.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'crm_deal_estimation/static/src/dashboard/**/*',
        ],
    },
    'installable': True,
    'application': False,
}
