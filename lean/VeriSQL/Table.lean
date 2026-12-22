/-!
What the proofs need to know about a table: its columns, its rows and its primary key.

The model holds only the columns that a query or the primary key uses. A real table may have
others, of any type. The code that reads the table must leave those out, but never a primary key
column: the shorter key could look unique when it is not. If the model cannot hold a key column,
the table must be refused.

There is no `NULL`. Values are whole numbers of any size. A fact proven for all of them also holds
for the smaller range of PostgreSQL's `integer`.
-/

namespace VeriSQL

/-- The column types VeriSQL supports. -/
inductive ColumnType where
  | integer
  deriving DecidableEq

structure Column where
  name : String
  type : ColumnType
  deriving DecidableEq

/-- One value per column. Positions are `Fin width`, so a position outside the row cannot exist. -/
abbrev Row (width : Nat) := Vector Int width

structure TableSchema (width : Nat) where
  columns : Vector Column width
  /-- The positions of the columns that together identify a row. -/
  primaryKey : List (Fin width)

variable {width : Nat}

/-- The values at these positions, in the order asked for. -/
def Row.valuesAt (row : Row width) (positions : List (Fin width)) : List Int :=
  positions.map fun position => row[position]

/-- No two rows share the same primary key values, which is what PostgreSQL enforces.

This describes only tables that have a primary key. With an empty key, all rows would share it, so
the model would allow at most one row. A real table without a key has no such limit. -/
def TableSchema.Allows (schema : TableSchema width) (rows : List (Row width)) : Prop :=
  rows.Pairwise fun row other => row.valuesAt schema.primaryKey ≠ other.valuesAt schema.primaryKey

instance (schema : TableSchema width) (rows : List (Row width)) : Decidable (schema.Allows rows) :=
  inferInstanceAs (Decidable (rows.Pairwise _))

end VeriSQL
