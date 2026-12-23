"""Static NSE trading-holiday calendar (UTC dates = IST calendar dates).

Used only to size expected 1m bars for Zerodha coverage. Days with 0 bars
that are weekends or in this set are treated as closed, not as gaps.
"""
from datetime import date
from typing import FrozenSet

# Official NSE capital-market holidays (closed for equity cash).
# Keep this list slightly generous: an extra holiday lowers expected bars
# (more lenient). A missing holiday raises expected bars (more 409s).
NSE_HOLIDAYS: FrozenSet[date] = frozenset(
    {
        # 2024
        date(2024, 1, 26),  # Republic Day
        date(2024, 3, 8),  # Maha Shivaratri
        date(2024, 3, 25),  # Holi
        date(2024, 3, 29),  # Good Friday
        date(2024, 4, 11),  # Eid-ul-Fitr
        date(2024, 4, 17),  # Ram Navami
        date(2024, 5, 1),  # Maharashtra Day
        date(2024, 6, 17),  # Eid-ul-Adha
        date(2024, 7, 17),  # Muharram
        date(2024, 8, 15),  # Independence Day
        date(2024, 10, 2),  # Gandhi Jayanti
        date(2024, 11, 1),  # Diwali Laxmi Puja
        date(2024, 11, 15),  # Guru Nanak Jayanti
        date(2024, 12, 25),  # Christmas
        # 2025
        date(2025, 1, 26),  # Republic Day
        date(2025, 2, 26),  # Maha Shivaratri
        date(2025, 3, 14),  # Holi
        date(2025, 3, 31),  # Eid-ul-Fitr
        date(2025, 4, 10),  # Mahavir Jayanti
        date(2025, 4, 14),  # Dr Ambedkar Jayanti
        date(2025, 4, 18),  # Good Friday
        date(2025, 5, 1),  # Maharashtra Day
        date(2025, 5, 12),  # Buddha Purnima
        date(2025, 6, 7),  # Eid-ul-Adha
        date(2025, 7, 6),  # Muharram
        date(2025, 8, 15),  # Independence Day
        date(2025, 8, 27),  # Ganesh Chaturthi
        date(2025, 10, 2),  # Gandhi Jayanti / Dussehra
        date(2025, 10, 21),  # Diwali Laxmi Puja
        date(2025, 10, 22),  # Diwali Balipratipada
        date(2025, 11, 5),  # Guru Nanak Jayanti
        date(2025, 12, 25),  # Christmas
        # 2026
        date(2026, 1, 26),  # Republic Day
        date(2026, 2, 15),  # Maha Shivaratri
        date(2026, 3, 3),  # Holi
        date(2026, 3, 21),  # Eid-ul-Fitr (approx)
        date(2026, 3, 26),  # Ram Navami
        date(2026, 4, 3),  # Good Friday
        date(2026, 4, 14),  # Dr Ambedkar Jayanti
        date(2026, 5, 1),  # Maharashtra Day
        date(2026, 5, 27),  # Eid-ul-Adha (approx)
        date(2026, 8, 15),  # Independence Day
        date(2026, 10, 2),  # Gandhi Jayanti
        date(2026, 11, 8),  # Diwali (approx)
        date(2026, 11, 24),  # Guru Nanak Jayanti
        date(2026, 12, 25),  # Christmas
    }
)


def is_nse_holiday(d: date) -> bool:
    return d in NSE_HOLIDAYS
