from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class LineItem(BaseModel):
    description: str
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=6)
    unit_price: Decimal = Field(ge=0, max_digits=18, decimal_places=6)
    amount: Decimal = Field(ge=0, max_digits=18, decimal_places=2)

    @model_validator(mode="after")
    def validate_amount(self):
        expected_amount = self.quantity * self.unit_price

        if (
            expected_amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            != self.amount
        ):
            raise ValueError(
                "line item amount must equal quantity multiplied by unit price"
            )

        return self


class Invoice(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    invoice_number: str = Field(min_length=1, max_length=100)
    vendor: str = Field(min_length=1, max_length=255)
    invoice_date: date
    due_date: date | None = None
    currency: str = Field(pattern="^[A-Z]{3}$")
    subtotal: Decimal = Field(ge=0, max_digits=18, decimal_places=2)
    tax: Decimal = Field(ge=0, max_digits=18, decimal_places=2)
    total: Decimal = Field(ge=0, max_digits=18, decimal_places=2)
    line_items: list[LineItem]

    @model_validator(mode="after")
    def validate_total(self):
        if (
            self.line_items
            and sum(item.amount for item in self.line_items) != self.subtotal
        ):
            raise ValueError("line items must add up to the subtotal")
        if self.subtotal + self.tax != self.total:
            raise ValueError("total must equal subtotal plus tax")

        return self
