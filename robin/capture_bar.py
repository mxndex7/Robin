"""Barra WinForms independente da janela principal, usada pela captura global."""

from typing import Callable

from .captures import CAPTURE_LIMIT
from .config import UI_DIR
from .window import DWMWA_WINDOW_CORNER_PREFERENCE, DWMWCP_ROUND, _set_dwm

# A barra é nativa. Mantemos seus valores sincronizados com ui/css/tokens.css.
COLOR_TOKENS = ("surface-1", "surface-2", "border", "text", "text-subtle",
                "accent", "accent-fill", "accent-fill-hover", "accent-fg", "error")
CAPTURE_COLORS = {
    "brasa": {
        "dark": ("#181414", "#201a1a", "#342b2b", "#f3ebe9", "#a0908d",
                 "#e04a50", "#7a1626", "#8f1c2f", "#ffffff", "#ff7a59"),
        "light": ("#eae5e3", "#fafafa", "#dbd2d0", "#1d1414", "#6b5a58",
                  "#9a1c2c", "#9a1c2c", "#7d1522", "#ffffff", "#a8310c"),
    },
    "caderno": {
        "dark": ("#1e1c1a", "#25221f", "#35312c", "#ece5d5", "#a0967f",
                 "#8aa35a", "#8aa35a", "#9db56c", "#1c1a16", "#ef9282"),
        "light": ("#e2ddd2", "#f4f1ea", "#cec7bb", "#24211b", "#5e5649",
                  "#3d4f24", "#3d4f24", "#2f3d1b", "#faf6ee", "#a23a2c"),
    },
    "ninho": {
        "dark": ("#171611", "#1d1c17", "#2e2b21", "#f1ecdc", "#a0977b",
                 "#c9952a", "#7d5a12", "#8f6817", "#ffffff", "#ff7a6e"),
        "light": ("#e4e0d4", "#fbf9f0", "#d2ccbd", "#211d12", "#645c44",
                  "#7a5600", "#7a5600", "#634600", "#ffffff", "#a3302a"),
    },
    "grafite": {
        "dark": ("#191919", "#202020", "#2e2e2e", "#ededed", "#969696",
                 "#e6e6e6", "#e6e6e6", "#ffffff", "#121212", "#ff6b78"),
        "light": ("#ececec", "#ffffff", "#dcdcdc", "#171717", "#5e5e5e",
                  "#1f1f1f", "#1f1f1f", "#3a3a3a", "#ffffff", "#c02437"),
    },
}
SHORTCUT_HINT = "Enter salva · Esc fecha"


class CaptureBar:
    def __init__(self, save: Callable[[str], dict], appearance: Callable[[], tuple[str, str]]):
        self._save = save
        self._appearance = appearance
        self._form = None

    def show(self) -> None:
        from System.Drawing import Point
        from System.Windows.Forms import Cursor, Screen

        if self._form is None:
            self._create()
        self._apply_appearance()
        form = self._form
        if not form.Visible:
            area = Screen.FromPoint(Cursor.Position).WorkingArea
            form.Width = min(self._preferred_width, area.Width)
            form.Location = Point(area.Left + (area.Width - form.Width) // 2, area.Top + area.Height // 5)
            form.Show()
        form.Activate()
        self._input.Focus()

    def dispose(self) -> None:
        if self._form is not None:
            self._form.Dispose()
            self._logo_image.Dispose()
            self._form = None

    def _create(self) -> None:
        from System.Drawing import Bitmap, ContentAlignment, Font, FontStyle, Size, SizeF
        from System.Windows.Forms import (
            AnchorStyles, AutoScaleMode, BorderStyle, Button, ColumnStyle, DockStyle, FlatStyle, Form,
            FormBorderStyle, FormStartPosition, Label, Padding, Panel, PictureBox, PictureBoxSizeMode,
            RowStyle, SizeType, TableLayoutPanel, TextBox,
        )

        form = Form()
        form.Text = "Captura rápida — Robin"
        form.AutoScaleDimensions = SizeF(96, 96)
        form.AutoScaleMode = AutoScaleMode.Dpi
        form.ClientSize = Size(590, 126)
        form.Padding = Padding(1)
        form.FormBorderStyle = getattr(FormBorderStyle, "None")
        form.StartPosition = FormStartPosition.Manual
        form.ShowInTaskbar = False
        form.TopMost = True
        form.KeyPreview = True
        form.Font = Font("Segoe UI", 10.0)

        layout = TableLayoutPanel()
        layout.Dock = DockStyle.Fill
        layout.Padding = Padding(14, 9, 14, 9)
        layout.ColumnCount = 3
        layout.RowCount = 3
        layout.ColumnStyles.Add(ColumnStyle(SizeType.Absolute, 33.0))
        layout.ColumnStyles.Add(ColumnStyle(SizeType.Percent, 100.0))
        layout.ColumnStyles.Add(ColumnStyle(SizeType.Absolute, 92.0))
        layout.RowStyles.Add(RowStyle(SizeType.Absolute, 32.0))
        layout.RowStyles.Add(RowStyle(SizeType.Absolute, 42.0))
        layout.RowStyles.Add(RowStyle(SizeType.Percent, 100.0))

        logo = PictureBox()
        logo.Anchor = AnchorStyles.Left
        logo.Margin = Padding(0)
        logo.Size = Size(25, 25)
        logo.SizeMode = PictureBoxSizeMode.Zoom
        with Bitmap(str(UI_DIR / "assets" / "brand" / "robin-32.png")) as source:
            self._logo_image = Bitmap(source)
        logo.Image = self._logo_image

        title = Label()
        title.Text = "Captura rápida"
        title.Font = Font("Segoe UI", 10.0, FontStyle.Bold)
        title.Margin = Padding(0)
        title.Dock = DockStyle.Fill
        title.TextAlign = ContentAlignment.MiddleLeft

        close = Button()
        close.Text = "×"
        close.AccessibleName = "Fechar captura rápida"
        close.Font = Font("Segoe UI", 14.0)
        close.Size = Size(30, 28)
        close.Anchor = AnchorStyles.Right
        close.Margin = Padding(0)
        close.TabIndex = 2
        close.Click += lambda *_: self._dismiss()

        edge = Panel()
        edge.Dock = DockStyle.Fill
        edge.Padding = Padding(1)
        edge.Margin = Padding(0, 4, 9, 0)
        edge.TabIndex = 0
        entry = TableLayoutPanel()
        entry.Dock = DockStyle.Fill
        entry.Padding = Padding(10, 0, 10, 0)
        entry.ColumnCount = 1
        entry.RowCount = 1
        entry.ColumnStyles.Add(ColumnStyle(SizeType.Percent, 100.0))
        entry.RowStyles.Add(RowStyle(SizeType.Percent, 100.0))
        field = TextBox()
        field.AccessibleName = "Anotação"
        field.MaxLength = CAPTURE_LIMIT
        field.BorderStyle = getattr(BorderStyle, "None")
        field.Anchor = AnchorStyles.Left | AnchorStyles.Right
        field.Margin = Padding(0)
        field.GotFocus += lambda *_: self._refresh_input_border()
        field.LostFocus += lambda *_: self._refresh_input_border()
        entry.Controls.Add(field, 0, 0)
        edge.Controls.Add(entry)

        save = Button()
        save.Text = "Salvar"
        save.Font = Font("Segoe UI", 10.0, FontStyle.Bold)
        save.Dock = DockStyle.Fill
        save.Margin = Padding(0, 4, 0, 0)
        save.TabIndex = 1
        save.Click += lambda *_: self._submit()
        form.AcceptButton = save

        for button in (close, save):
            button.FlatStyle = FlatStyle.Flat
            button.FlatAppearance.BorderSize = 0
            button.UseVisualStyleBackColor = False

        hint = Label()
        hint.Text = SHORTCUT_HINT
        hint.Font = Font("Segoe UI", 9.0)
        hint.Margin = Padding(0, 3, 0, 0)
        hint.AutoEllipsis = True
        hint.Dock = DockStyle.Fill
        hint.TextAlign = ContentAlignment.MiddleLeft

        layout.Controls.Add(logo, 0, 0)
        layout.Controls.Add(title, 1, 0)
        layout.Controls.Add(close, 2, 0)
        layout.Controls.Add(edge, 0, 1)
        layout.SetColumnSpan(edge, 2)
        layout.Controls.Add(save, 2, 1)
        layout.Controls.Add(hint, 0, 2)
        layout.SetColumnSpan(hint, 3)
        form.Controls.Add(layout)
        form.KeyDown += self._on_key
        form.FormClosing += self._on_close
        form.Deactivate += lambda *_: form.Hide() if form.Visible else None
        form.HandleCreated += lambda *_: _set_dwm(
            int(form.Handle.ToInt64()), DWMWA_WINDOW_CORNER_PREFERENCE, DWMWCP_ROUND,
        )

        self._form, self._layout, self._title, self._close = form, layout, title, close
        self._edge, self._entry, self._input = edge, entry, field
        self._save_button, self._hint = save, hint
        form.PerformAutoScale()
        self._preferred_width = form.Width

    def _apply_appearance(self) -> None:
        from System.Drawing import ColorTranslator

        palette, theme = self._appearance()
        colors = {
            name: ColorTranslator.FromHtml(value)
            for name, value in zip(COLOR_TOKENS, CAPTURE_COLORS[palette][theme], strict=True)
        }
        self._colors = colors
        self._form.BackColor = colors["border"]
        self._layout.BackColor = self._close.BackColor = colors["surface-1"]
        self._entry.BackColor = self._input.BackColor = colors["surface-2"]
        self._title.ForeColor = self._input.ForeColor = colors["text"]
        self._close.ForeColor = colors["text-subtle"]
        self._close.FlatAppearance.MouseOverBackColor = colors["surface-2"]
        self._close.FlatAppearance.MouseDownBackColor = colors["border"]
        self._save_button.BackColor = colors["accent-fill"]
        self._save_button.ForeColor = colors["accent-fg"]
        self._save_button.FlatAppearance.MouseOverBackColor = colors["accent-fill-hover"]
        self._save_button.FlatAppearance.MouseDownBackColor = colors["accent-fill-hover"]
        self._hint.ForeColor = colors["text-subtle" if self._hint.Text == SHORTCUT_HINT else "error"]
        self._refresh_input_border()

    def _refresh_input_border(self) -> None:
        self._edge.BackColor = self._colors["accent" if self._input.Focused else "border"]

    def _dismiss(self) -> None:
        self._input.Clear()
        self._hint.Text = SHORTCUT_HINT
        self._hint.ForeColor = self._colors["text-subtle"]
        self._form.Hide()

    def _submit(self) -> None:
        result = self._save(self._input.Text)
        if result.get("ok"):
            self._dismiss()
        else:
            self._hint.Text = result.get("error", "Não foi possível salvar.")
            self._hint.ForeColor = self._colors["error"]
            self._input.Focus()

    def _on_key(self, _sender, event) -> None:
        from System.Windows.Forms import Keys

        if event.KeyCode == Keys.Escape:
            event.SuppressKeyPress = True
            self._dismiss()

    def _on_close(self, _sender, event) -> None:
        if str(event.CloseReason) == "UserClosing":
            event.Cancel = True
            self._dismiss()
