import VeriSQL.Table

/-!
The one form of query VeriSQL supports, and the answer it gives:

    SELECT [DISTINCT] column [, column ...] FROM table [WHERE column = whole_number]

An answer is a list of rows because repeated rows count.
-/

namespace VeriSQL

/-- What a query does with repeated rows. `remove` is SQL's `DISTINCT`. -/
inductive Repeats where
  | keep
  | remove
  deriving DecidableEq

/-- The condition `column = value`. -/
structure ColumnEquals (width : Nat) where
  column : Fin width
  value : Int
  deriving DecidableEq

structure Query (width : Nat) where
  repeats : Repeats
  /-- The positions of the returned columns, in the order they are returned. -/
  columns : List (Fin width)
  /-- The `WHERE` condition, if there is one. -/
  filter : Option (ColumnEquals width)
  deriving DecidableEq

variable {width : Nat}

def ColumnEquals.holdsFor (condition : ColumnEquals width) (row : Row width) : Bool :=
  row[condition.column] == condition.value

/-- Whether the row passes `WHERE`. Every row does when there is no condition. -/
def Query.matchesRow (query : Query width) (row : Row width) : Bool :=
  query.filter.all fun condition => condition.holdsFor row

/-- The returned columns of every matching row, before `DISTINCT`. -/
def Query.selectedRows (query : Query width) (rows : List (Row width)) : List (List Int) :=
  (rows.filter query.matchesRow).map fun row => row.valuesAt query.columns

/-- The rows the query returns. -/
def Query.answer (query : Query width) (rows : List (Row width)) : List (List Int) :=
  match query.repeats with
  | .keep => query.selectedRows rows
  | .remove => (query.selectedRows rows).eraseDups

/-- The names and types of the returned columns, in order. They are part of the answer too. -/
def Query.outputColumns (query : Query width) (schema : TableSchema width) : List Column :=
  query.columns.map fun position => schema.columns[position]

/-- Both queries return the same rows, each the same number of times, in any order, and the same
output columns in the same order. -/
def Query.SameAnswer (query other : Query width) (schema : TableSchema width)
    (rows : List (Row width)) : Prop :=
  (query.answer rows).Perm (other.answer rows) ∧
    query.outputColumns schema = other.outputColumns schema

instance (query other : Query width) (schema : TableSchema width) (rows : List (Row width)) :
    Decidable (query.SameAnswer other schema rows) :=
  inferInstanceAs (Decidable (_ ∧ _))

end VeriSQL
