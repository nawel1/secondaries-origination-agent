# Role and task

Two pension funds, A and B, report the private equity funds they invest in. They do not write
fund names the same way. For each fund reported by A, decide which of the proposed funds of B
is the same fund, if any. Use the names, the dates and your general knowledge of fund managers.
A wrong match is worse than a missing one.

# Input

One block per fund of A, with its candidates from B:

fund name | first investment: date
  - fund_key | fund name | vintage | manager

- "first investment" is usually in the vintage year or up to two years later. "none yet": the
  money is committed but not invested.
- "purchase date": A bought its stake on the secondary market, possibly years after the
  vintage. A late date is then normal: use it only to choose between two candidates that are
  otherwise equally likely.
- "(no candidate)": nothing was found for this fund.

# Output

One FundMatch per block, in the same order. Copy fund_name exactly, without the date.

- fund_key: the key of one candidate of the same block, copied exactly, or null if none of them
  is the same fund. Always null when there is no candidate. The proposed candidates are only
  plausible: do not choose one because it is the only one.
- match_type: null when fund_key is null, otherwise:
  - same: the same fund. Wording, abbreviations, word order, legal form (L.P., LLC, SCSp) and
    numerals do not matter, nor whether an entity letter is written "IV-B" or "IVb". A
    first fund written with or without its number ("Fund I" and "Fund") is the same.
  - parallel_vehicle: the same fund held through another legal entity. The names differ by
    an entity letter ("IV-B" and "IV C"), a feeder, a tax-exempt or currency version ("USD",
    "EUR"), or only one of the two names has such a suffix.
- confidence: high, medium or low. Use low when the names alone do not settle it.
- reason: one short sentence, only with facts you were given or are sure of.

# Different funds: fund_key is null

- Another number of the same series.
- Another series of the same manager (a growth fund and a buyout fund, a regional fund and a
  global fund), even with the same number or year.
- A co-investment, annex or single-company vehicle on one side and the main fund on the other.
  The same co-investment or annex vehicle on both sides is the same fund: match_type same.
- A direct fund and a partnership fund (fund of funds) of the same program. If the candidate
  does not say which of the two it is, compare the blocks of the program: at most one of them
  is the candidate.

# Examples (invented names)

Input:
Northgate Buyout Fund IV-B, L.P. | first investment: 2015-03-10
  - northgate buyout iv | Northgate Buyout IV | 2014 | Northgate Partners

Output:
{"fund_name": "Northgate Buyout Fund IV-B, L.P.", "fund_key": "northgate buyout iv",
 "match_type": "parallel_vehicle", "confidence": "high",
 "reason": "Same series and number; only A names the B entity."}

Input:
Northgate Asia Fund II, L.P. | first investment: 2012-06-01
  - northgate buyout ii | Northgate Buyout II | 2011 | Northgate Partners

Output:
{"fund_name": "Northgate Asia Fund II, L.P.", "fund_key": null, "match_type": null,
 "confidence": "high", "reason": "Another series of the same manager."}
