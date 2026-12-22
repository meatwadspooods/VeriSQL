import VeriSQL.Query

/-!
Why `DISTINCT` has nothing to remove when a query returns the whole primary key.

1. `WHERE` only drops rows, so the remaining rows still have different primary keys.
2. Rows that look the same in the answer have the same primary key, because all of it is returned.
3. So no two rows look the same in the answer.
4. `DISTINCT` leaves a list without repeats unchanged.
-/

namespace VeriSQL

variable {width : Nat}

/-- Every primary key column is among the returned columns, in any order. -/
def Query.ReturnsWholeKey (query : Query width) (schema : TableSchema width) : Prop :=
  ∀ position ∈ schema.primaryKey, position ∈ query.columns

/-- Fact 1. Dropping rows keeps the primary key unique. -/
theorem TableSchema.Allows.filter {schema : TableSchema width} {rows : List (Row width)}
    (allowed : schema.Allows rows) (keeps : Row width → Bool) :
    schema.Allows (rows.filter keeps) :=
  List.Pairwise.filter keeps allowed

/-- Fact 2. Rows that look the same in the answer have the same primary key. -/
theorem Query.ReturnsWholeKey.key_eq {query : Query width} {schema : TableSchema width}
    (returnsKey : query.ReturnsWholeKey schema) {row other : Row width}
    (sameOutput : row.valuesAt query.columns = other.valuesAt query.columns) :
    row.valuesAt schema.primaryKey = other.valuesAt schema.primaryKey := by
  have sameValue := List.map_inj_left.mp sameOutput
  exact List.map_inj_left.mpr fun position inKey => sameValue position (returnsKey position inKey)

/-- Fact 3. The answer has no repeated rows, even before `DISTINCT`. -/
theorem Query.ReturnsWholeKey.selectedRows_nodup {query : Query width}
    {schema : TableSchema width} {rows : List (Row width)}
    (returnsKey : query.ReturnsWholeKey schema) (allowed : schema.Allows rows) :
    (query.selectedRows rows).Nodup :=
  List.Pairwise.map _
    (fun _ _ differentKeys sameOutput => differentKeys (returnsKey.key_eq sameOutput))
    (allowed.filter query.matchesRow)

/-- Fact 4. Removing repeats from a list without repeats changes nothing. -/
theorem eraseDups_eq_self_of_nodup {α : Type} [BEq α] [LawfulBEq α] :
    {values : List α} → values.Nodup → values.eraseDups = values
  | [], _ => rfl
  | value :: rest, nodup => by
    have ⟨notInRest, restNodup⟩ := List.nodup_cons.mp nodup
    have nothingToDrop : rest.filter (fun other => !other == value) = rest :=
      List.filter_eq_self.mpr fun other inRest => by
        simpa using fun same : other = value => notInRest (same ▸ inRest)
    rw [List.eraseDups_cons, nothingToDrop, eraseDups_eq_self_of_nodup restNodup]

end VeriSQL
