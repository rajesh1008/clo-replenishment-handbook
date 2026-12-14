from fractions import Fraction

starting_healthcare, cash_to_invest, test_denominator = 20, 10, 100
cap = Fraction(1, 4)
for name, healthcare_add, expected in [("healthcare", 10, False), ("industrial", 0, True)]:
    assert healthcare_add <= cash_to_invest
    share = Fraction(starting_healthcare + healthcare_add, test_denominator)
    passes_sector_test = share <= cap
    assert passes_sector_test == expected
    print(f"{name}: healthcare share {float(100*share):.0f}%; sector test passes {passes_sector_test}")
