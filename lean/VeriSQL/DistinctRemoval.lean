import VeriSQL.Query

/-!
The rule for removing `DISTINCT`, and the proof that it never changes the answer.

When a query returns the whole primary key, `DISTINCT` has nothing to remove:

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

/-- The rule: when VeriSQL may remove `DISTINCT`.

A table without a primary key has an empty list here. "Every key column is returned" would then be
true with nothing to rely on, so the rule refuses it. -/
def Query.CanDropDistinct (query : Query width) (schema : TableSchema width) : Prop :=
  query.repeats = .remove ∧ schema.primaryKey ≠ [] ∧ query.ReturnsWholeKey schema

/-- Lets Lean run the rule on a given query, so the check that runs is the one that is proven. -/
instance (query : Query width) (schema : TableSchema width) :
    Decidable (query.CanDropDistinct schema) :=
  inferInstanceAs (Decidable (_ ∧ _ ∧ ∀ position ∈ schema.primaryKey, position ∈ query.columns))

/-- The same query with only `DISTINCT` removed. -/
def Query.withoutDistinct (query : Query width) : Query width :=
  { query with repeats := .keep }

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

/-- Rule R01. If the rule accepts a query, removing `DISTINCT` gives the same answer for all rows
the table allows. -/
theorem Query.CanDropDistinct.sameAnswer {query : Query width} {schema : TableSchema width}
    {rows : List (Row width)} (accepted : query.CanDropDistinct schema)
    (allowed : schema.Allows rows) :
    query.SameAnswer query.withoutDistinct schema rows := by
  obtain ⟨hasDistinct, _, returnsKey⟩ := accepted
  have sameRows : query.answer rows = query.withoutDistinct.answer rows := by
    simp only [Query.answer, hasDistinct]
    exact eraseDups_eq_self_of_nodup (returnsKey.selectedRows_nodup allowed)
  exact ⟨.of_eq sameRows, rfl⟩

-- Fails the build if the proof starts to rely on anything beyond Lean's standard assumptions.
/--
info: 'VeriSQL.Query.CanDropDistinct.sameAnswer' depends on axioms: [propext, Classical.choice, Quot.sound]
-/
#guard_msgs in
#print axioms Query.CanDropDistinct.sameAnswer

end VeriSQL
