import VeriSQL.Certificate

/-!
Worked examples of the checker's answers: one query on `demo.holdings`, then what happens when a
single part of its certificate changes. Lean evaluates each one during the build.
-/

namespace VeriSQL.CertificateExamples

/-- `SELECT DISTINCT account_id, asset_id, units FROM demo.holdings WHERE account_id = 7` -/
def holdingsOfAccount7 : SentQuery where
  table := ⟨⟨"demo", "holdings"⟩, ["account_id", "asset_id", "units"], [0, 1]⟩
  repeats := .remove
  columns := [0, 1, 2]
  filter := some ⟨0, 7⟩

/-- The certificate for a query and the same query without `DISTINCT`. -/
def dropDistinct (query : SentQuery) : Certificate :=
  ⟨query, { query with repeats := .keep }⟩

/-- The answer for a certificate that is written correctly. -/
def answerTo (certificate : Certificate) : Answer :=
  check certificate.text

/-- The same certificate as text, so that a change of the format is noticed. -/
def exactText : String :=
  "{\"candidate\":{\"columns\":[0,1,2],\"filter\":{\"column\":0,\"value\":7},\"repeats\":\"keep\"," ++
  "\"table\":{\"columns\":[\"account_id\",\"asset_id\",\"units\"]," ++
  "\"name\":{\"name\":\"holdings\",\"schema\":\"demo\"},\"primary_key\":[0,1]}}," ++
  "\"original\":{\"columns\":[0,1,2],\"filter\":{\"column\":0,\"value\":7},\"repeats\":\"remove\"," ++
  "\"table\":{\"columns\":[\"account_id\",\"asset_id\",\"units\"]," ++
  "\"name\":{\"name\":\"holdings\",\"schema\":\"demo\"},\"primary_key\":[0,1]}}}"

/-! ### Accepted -/

#guard (dropDistinct holdingsOfAccount7).text == exactText
#guard check exactText == .accepted

/-- Without `WHERE`, the text says `"filter":null`. -/
def allHoldings : SentQuery := { holdingsOfAccount7 with filter := none }

#guard answerTo (dropDistinct allHoldings) == .accepted
#guard ((dropDistinct allHoldings).text.splitOn "\"filter\":null").length == 3

-- The primary key may be returned in any order.
#guard answerTo (dropDistinct { holdingsOfAccount7 with columns := [2, 1, 0] }) == .accepted
#guard answerTo (dropDistinct { holdingsOfAccount7 with filter := some ⟨2, 2147483647⟩ }) == .accepted

-- `WHERE` may use a column that is not returned.
#guard answerTo (dropDistinct { holdingsOfAccount7 with columns := [0, 1], filter := some ⟨2, 5⟩ }) ==
  .accepted

/-! ### Rejected: the rule does not allow it -/

-- Part of the primary key is missing.
#guard answerTo (dropDistinct { holdingsOfAccount7 with columns := [0, 2] }) == .rejected
-- There is no `DISTINCT` to remove.
#guard answerTo (dropDistinct { holdingsOfAccount7 with repeats := .keep }) == .rejected
#guard answerTo (dropDistinct { holdingsOfAccount7 with
  table := { holdingsOfAccount7.table with primary_key := [] } }) == .rejected

/-! ### Rejected: a position does not exist -/

#guard answerTo (dropDistinct { holdingsOfAccount7 with columns := [0, 1, 3] }) == .rejected
#guard answerTo (dropDistinct { holdingsOfAccount7 with filter := some ⟨3, 7⟩ }) == .rejected
#guard answerTo (dropDistinct { holdingsOfAccount7 with
  table := { holdingsOfAccount7.table with primary_key := [0, 1, 3] } }) == .rejected

/-- The answer when only the original has a wrong position, and the candidate just leaves it out. -/
def answerToWrongOriginal (original : SentQuery) : Answer :=
  answerTo ⟨original, original.translate.withoutDistinct.sent⟩

#guard answerToWrongOriginal holdingsOfAccount7 == .accepted
#guard answerToWrongOriginal { holdingsOfAccount7 with columns := [0, 1, 3] } == .rejected
#guard answerToWrongOriginal { holdingsOfAccount7 with filter := some ⟨3, 7⟩ } == .rejected
#guard answerToWrongOriginal { holdingsOfAccount7 with
  table := { holdingsOfAccount7.table with primary_key := [0, 1, 3] } } == .rejected

/-! ### Rejected: the candidate differs in more than `DISTINCT` -/

/-- The answer when the candidate is this query instead. -/
def answerToCandidate (candidate : SentQuery) : Answer :=
  answerTo ⟨holdingsOfAccount7, { candidate with repeats := .keep }⟩

#guard answerToCandidate holdingsOfAccount7 == .accepted
#guard answerTo ⟨holdingsOfAccount7, holdingsOfAccount7⟩ == .rejected
#guard answerToCandidate { holdingsOfAccount7 with columns := [1, 0, 2] } == .rejected
#guard answerToCandidate { holdingsOfAccount7 with columns := [0, 1] } == .rejected
#guard answerToCandidate { holdingsOfAccount7 with filter := none } == .rejected
#guard answerToCandidate { holdingsOfAccount7 with filter := some ⟨0, 8⟩ } == .rejected
#guard answerToCandidate { holdingsOfAccount7 with filter := some ⟨1, 7⟩ } == .rejected

/-- The answer when the candidate reads this table instead. -/
def answerToTable (table : SentTable) : Answer :=
  answerToCandidate { holdingsOfAccount7 with table := table }

#guard answerToTable { holdingsOfAccount7.table with name := ⟨"other", "holdings"⟩ } == .rejected
#guard answerToTable { holdingsOfAccount7.table with name := ⟨"demo", "other"⟩ } == .rejected
#guard answerToTable { holdingsOfAccount7.table with primary_key := [0] } == .rejected
#guard answerToTable { holdingsOfAccount7.table with
  columns := ["account_id", "asset_id", "price"] } == .rejected

/-! ### Unreadable: the text is not exactly what Lean would write -/

/-- The answer when one piece of the correct text is replaced everywhere. -/
def answerToEdit (piece replacement : String) : Answer :=
  check (exactText.replace piece replacement)

#guard check "" == .unreadable
#guard check "{}" == .unreadable
#guard check (exactText.dropEnd 1).copy == .unreadable
#guard check (exactText ++ "\n") == .unreadable
#guard check (exactText ++ exactText) == .unreadable
#guard answerToEdit "," ", " == .unreadable
#guard answerToEdit "\"value\":7" "\"value\":7.0" == .unreadable
#guard answerToEdit "\"value\":7" "\"value\":\"7\"" == .unreadable
#guard answerToEdit "[0,1,2]" "[0,1,-2]" == .unreadable
#guard answerToEdit "\"filter\":{\"column\":0,\"value\":7}," "" == .unreadable
-- A field that Lean does not know, and a field that is there twice.
#guard answerToEdit "\"repeats\"" "\"limit\":1,\"repeats\"" == .unreadable
#guard answerToEdit "\"repeats\":\"remove\"" "\"repeats\":\"keep\",\"repeats\":\"remove\"" ==
  .unreadable

end VeriSQL.CertificateExamples
