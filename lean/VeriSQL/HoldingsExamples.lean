import VeriSQL.Query

/-!
Worked examples Q01 to Q03 on the `demo.holdings` table from `fixtures/holdings.sql`.

Lean evaluates each one during the build. `tests/integration/test_distinct_removal.py` runs the
same three cases on PostgreSQL, with its own rows.
-/

namespace VeriSQL.HoldingsExamples

abbrev accountId : Fin 3 := 0
abbrev assetId : Fin 3 := 1
abbrev units : Fin 3 := 2

def holdings : TableSchema 3 where
  columns := #v[⟨"account_id", .integer⟩, ⟨"asset_id", .integer⟩, ⟨"units", .integer⟩]
  primaryKey := [accountId, assetId]

/-- Account 7 holds the same number of units twice. Account 8 is there for `WHERE` to drop. -/
def threeHoldings : List (Row 3) := [#v[7, 11, 5], #v[7, 12, 5], #v[8, 11, 5]]

example : holdings.Allows threeHoldings := by decide

example : ¬ holdings.Allows [#v[7, 11, 5], #v[7, 11, 9]] := by decide

/-! ### Q01: the whole primary key is returned, so `DISTINCT` changes nothing -/

/-- `SELECT [DISTINCT] account_id, asset_id, units FROM demo.holdings WHERE account_id = 7` -/
def holdingsOfAccount7 (repeats : Repeats) : Query 3 where
  repeats := repeats
  columns := [accountId, assetId, units]
  filter := some ⟨accountId, 7⟩

example (repeats : Repeats) : (holdingsOfAccount7 repeats).answer [] = [] := by
  cases repeats <;> decide

example (repeats : Repeats) :
    ((holdingsOfAccount7 repeats).answer [#v[7, 11, 5], #v[8, 11, 5]]).Perm [[7, 11, 5]] := by
  cases repeats <;> decide

example (repeats : Repeats) :
    ((holdingsOfAccount7 repeats).answer threeHoldings).Perm [[7, 11, 5], [7, 12, 5]] := by
  cases repeats <;> decide

example (repeats : Repeats) : (holdingsOfAccount7 repeats).outputColumns holdings =
    [⟨"account_id", .integer⟩, ⟨"asset_id", .integer⟩, ⟨"units", .integer⟩] := by
  cases repeats <;> decide

/-! ### Q02: part of the primary key is missing, so `DISTINCT` matters -/

/-- `SELECT [DISTINCT] account_id, units FROM demo.holdings` -/
def unitsByAccount (repeats : Repeats) : Query 3 where
  repeats := repeats
  columns := [accountId, units]
  filter := none

example : ((unitsByAccount .remove).answer threeHoldings).Perm [[7, 5], [8, 5]] := by decide

example : ((unitsByAccount .keep).answer threeHoldings).Perm [[7, 5], [7, 5], [8, 5]] := by decide

/-! ### Q03: swapped columns are a different answer, even when the values match -/

/-- `SELECT DISTINCT account_id, asset_id FROM demo.holdings` -/
def accountThenAsset : Query 3 where
  repeats := .remove
  columns := [accountId, assetId]
  filter := none

/-- `SELECT asset_id, account_id FROM demo.holdings` -/
def assetThenAccount : Query 3 where
  repeats := .keep
  columns := [assetId, accountId]
  filter := none

example : accountThenAsset.answer [#v[7, 7, 5]] = [[7, 7]] := by decide

example : assetThenAccount.answer [#v[7, 7, 5]] = [[7, 7]] := by decide

example : accountThenAsset.outputColumns holdings =
    [⟨"account_id", .integer⟩, ⟨"asset_id", .integer⟩] := by decide

example : assetThenAccount.outputColumns holdings =
    [⟨"asset_id", .integer⟩, ⟨"account_id", .integer⟩] := by decide

/-- Different values show that each one follows its column. -/
example : assetThenAccount.answer [#v[7, 11, 5]] = [[11, 7]] := by decide

end VeriSQL.HoldingsExamples
