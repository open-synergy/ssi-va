# Copyright 2026 OpenSynergy Indonesia
# Copyright 2026 PT. Simetri Sinergi Indonesia
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError
from odoo.osv import expression


class VaGeneratorSourceData(models.Model):
    """
    Represents one source record (e.g. a partner) that a Virtual
    Account (VA) generator document (``va_generator``) generates VA
    numbers for. Populated through a dedicated wizard (implemented
    separately) or directly via ORM — not meant to be filled in
    manually by the user.
    """

    _name = "va_generator.source_data"
    _description = "Virtual Account Generator - Source Data"
    _order = "va_generator_id, id"

    va_generator_id = fields.Many2one(
        string="# VA Generator",
        comodel_name="va_generator",
        required=True,
        ondelete="cascade",
        help="VA generator document that this source data line belongs to.",
    )
    model_id = fields.Many2one(
        string="Source Model",
        comodel_name="ir.model",
        required=True,
        ondelete="cascade",
        help="Technical model of the source record that Virtual "
        "Account numbers are generated for.",
    )
    model_name = fields.Char(
        related="model_id.model",
        store=True,
        readonly=True,
        compute_sudo=True,
        help="Technical name of the source model, derived from Source "
        "Model. Used to resolve the source record.",
    )
    res_id = fields.Integer(
        string="Source Record ID",
        required=True,
        help="Database ID of the source record within Source Model.",
    )
    source_data_id = fields.Reference(
        string="Source Data",
        selection="_selection_target_model",
        compute="_compute_source_data_id",
        compute_sudo=True,
        store=False,
        help="Read-only reference to the source record, derived from "
        "Source Model and Source Record ID. Used for display/"
        "navigation purposes only.",
    )
    generation_state = fields.Selection(
        string="Generation Status",
        selection=[
            ("pending", "Pending"),
            ("to_generate", "To Generate"),
            ("skipped", "Skipped"),
            ("generated", "Generated"),
        ],
        required=True,
        default="pending",
        readonly=True,
        help="Outcome of Virtual Account generation for this line. "
        "Pending = not evaluated yet (before confirm). To Generate = "
        "evaluated at confirm, at least one Virtual Account number "
        "does not exist yet. Skipped = every Virtual Account number "
        "computed for this line already exists as a bank account, so "
        "none was (or will be) created for it. Generated = at least "
        "one bank account was actually created for this line when "
        "the document reached done.",
    )
    acc_number = fields.Char(
        string="VA Number",
        readonly=True,
        help="Virtual Account number(s) computed for this line, as of "
        "the last evaluation (confirm or done). Multiple numbers "
        "(when the biller/merchant holds more than one code for the "
        "document's bank) are joined with ', '.",
    )
    existing_bank_account_ids = fields.Many2many(
        string="Existing Bank Accounts",
        comodel_name="res.partner.bank",
        relation="va_generator_source_data_2_res_partner_bank",
        column1="source_data_id",
        column2="bank_account_id",
        readonly=True,
        help="Already-existing bank account(s) that collide with one "
        "or more of this line's computed Virtual Account number(s) "
        "(same sanitized account number and company), causing that "
        "number to be skipped instead of generating a duplicate.",
    )

    @api.model
    def _selection_target_model(self):
        return [(model.model, model.name) for model in self.env["ir.model"].search([])]

    @api.depends("model_name", "res_id")
    def _compute_source_data_id(self):
        """Build the display reference from model name and record ID.

        :return: nothing; assigns ``source_data_id``
        """
        for record in self:
            result = False
            if record.model_name and record.res_id:
                result = "%s,%s" % (record.model_name, record.res_id)
            record.source_data_id = result

    @api.constrains("va_generator_id", "model_id", "res_id")
    def _check_duplicate_source_data(self):
        """Ensure a source record is not added twice to the same generator.

        Raises ``ValidationError`` when another
        ``va_generator.source_data`` line already exists for the
        same ``va_generator_id``, ``model_id`` and ``res_id``
        combination.
        """
        for record in self.sudo():
            if not record._check_duplicate_source_data_condition():
                error_message = (
                    _(
                        """
Context: Create/update Virtual Account generator source data
Database ID: %s
Problem: Source record %s (ID %s) is already added to this VA generator
Solution: Remove the duplicate source data line, or edit the existing \
one instead of adding a new one
"""
                    )
                    % (
                        record.id,
                        record.model_id.name,
                        record.res_id,
                    )
                )
                raise ValidationError(error_message)

    def _check_duplicate_source_data_condition(self):
        """Return whether this record's source is still unique for its generator.

        :return: ``True`` when no other
            ``va_generator.source_data`` shares the same
            ``va_generator_id``/``model_id``/``res_id`` combination,
            ``False`` otherwise
        """
        self.ensure_one()
        if not self.va_generator_id or not self.model_id or not self.res_id:
            return True
        duplicate = self.search(
            [
                ("id", "!=", self.id),
                ("va_generator_id", "=", self.va_generator_id.id),
                ("model_id", "=", self.model_id.id),
                ("res_id", "=", self.res_id),
            ]
        )
        return not duplicate

    def name_get(self):
        """Build a display name from the document and the source record.

        Overridden so this model reads informatively when selected
        from a Many2one dropdown.

        :return: list of ``(id, name)`` tuples
        """
        result = []
        for record in self:
            name = "%s - %s" % (
                record.va_generator_id.name or "/",
                record._get_source_display_name(),
            )
            result.append((record.id, name))
        return result

    def _get_source_display_name(self):
        """Return the display name of the source record of this line.

        Falls back to ``<model_name>,<res_id>`` when the source model
        is not registered or the source record no longer exists.

        :return: display name string
        """
        self.ensure_one()
        if self.model_name in self.env:
            source = self.env[self.model_name].sudo().browse(self.res_id).exists()
            if source:
                return source.display_name
        return "%s,%s" % (self.model_name, self.res_id)

    @api.model
    def _name_search(
        self, name="", args=None, operator="ilike", limit=100, name_get_uid=None
    ):
        """Search by document number or VA number.

        An empty search term or a negative operator falls back to the
        default implementation.

        :param name: text typed in the Many2one dropdown
        :param args: extra search domain
        :param operator: comparison operator applied to every column
        :param limit: maximum number of records to return
        :param name_get_uid: user used to check access rights
        :return: matching record IDs
        """
        if not name or operator in expression.NEGATIVE_TERM_OPERATORS:
            return super()._name_search(
                name,
                args=args,
                operator=operator,
                limit=limit,
                name_get_uid=name_get_uid,
            )
        domain = [
            "|",
            ("va_generator_id.name", operator, name),
            ("acc_number", operator, name),
        ]
        return self._search(
            expression.AND([domain, args or []]),
            limit=limit,
            access_rights_uid=name_get_uid,
        )
