# -*- coding: utf-8 -*-
def migrate(cr, version):
    from odoo import SUPERUSER_ID, api

    from odoo.addons.queen_style.hooks import post_init_hook

    env = api.Environment(cr, SUPERUSER_ID, {})
    post_init_hook(env)
