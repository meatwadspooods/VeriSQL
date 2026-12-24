import Lean.Data.Json
import VeriSQL.DistinctRemoval

/-!
The check of one suggested change, and the proof that an accepted change never changes the answer.

A certificate holds two complete queries: the original and the candidate. It arrives as JSON from a
program that nobody has proven correct, so nothing in it is trusted. It cannot hold a proof or any
other Lean code.

1. The text must be exactly what Lean would write for the certificate it read. This refuses unknown
   fields, repeated fields and other spellings of a number.
2. The original is translated into the `Query` that the proofs use, and written back. Both must be
   the same, so the proof does not depend on the translation being right.
3. The candidate must be exactly the original without `DISTINCT`.
4. The proven rule must accept the original.
-/

namespace VeriSQL

open Lean (FromJson Json ToJson fromJson? toJson)

/-! ### What is sent -/

deriving instance FromJson, ToJson for Repeats

structure SentTableName where
  schema : String
  name : String
  deriving DecidableEq, FromJson, ToJson

/-- The columns that the query or the primary key uses. All of them are integers. Python writes the
same field names, which is why they are not in Lean's usual style. -/
structure SentTable where
  name : SentTableName
  columns : List String
  /-- Positions in `columns`, counted from 0. They can be wrong: nothing has checked them yet. -/
  primary_key : List Nat
  deriving DecidableEq, FromJson, ToJson

structure SentFilter where
  column : Nat
  value : Int
  deriving DecidableEq, FromJson, ToJson

structure SentQuery where
  table : SentTable
  repeats : Repeats
  columns : List Nat
  filter : Option SentFilter
  deriving DecidableEq, FromJson, ToJson

structure Certificate where
  original : SentQuery
  candidate : SentQuery
  deriving DecidableEq, FromJson, ToJson

/-- The only accepted way to write this certificate. -/
def Certificate.text (certificate : Certificate) : String :=
  (toJson certificate).compress

/-! ### What the proofs use -/

/-- A query together with its table, in the form the proofs use. -/
structure TableQuery where
  name : SentTableName
  width : Nat
  schema : TableSchema width
  query : Query width

/-- How a proven query is sent. This says what a certificate means. -/
def TableQuery.sent (proven : TableQuery) : SentQuery where
  table :=
    { name := proven.name
      columns := proven.schema.columns.toList.map (·.name)
      primary_key := proven.schema.primaryKey.map (·.val) }
  repeats := proven.query.repeats
  columns := proven.query.columns.map (·.val)
  filter := proven.query.filter.map fun condition => ⟨condition.column, condition.value⟩

def TableQuery.withoutDistinct (proven : TableQuery) : TableQuery :=
  { proven with query := proven.query.withoutDistinct }

/-- The position, if a table of this width has it. -/
def position? (width position : Nat) : Option (Fin width) :=
  if inside : position < width then some ⟨position, inside⟩ else none

/-- Translates a sent query. Positions that do not exist are left out, so the result can be another
query. `Certificate.Accepts` notices that. -/
def SentQuery.translate (sent : SentQuery) : TableQuery where
  name := sent.table.name
  width := sent.table.columns.length
  schema :=
    { columns := ⟨(sent.table.columns.map (⟨·, .integer⟩)).toArray, by simp⟩
      primaryKey := sent.table.primary_key.filterMap (position? _) }
  query :=
    { repeats := sent.repeats
      columns := sent.columns.filterMap (position? _)
      filter := sent.filter.bind fun condition =>
        (position? _ condition.column).map (⟨·, condition.value⟩) }

/-! ### The check -/

/-- The certificate describes this query, and the rule allows exactly this change. -/
def Certificate.Accepts (certificate : Certificate) (proven : TableQuery) : Prop :=
  certificate.original = proven.sent ∧
    certificate.candidate = proven.withoutDistinct.sent ∧
    proven.query.CanDropDistinct proven.schema

instance (certificate : Certificate) (proven : TableQuery) :
    Decidable (certificate.Accepts proven) :=
  inferInstanceAs (Decidable (_ ∧ _ ∧ _))

inductive Answer where
  | accepted
  /-- The certificate is written correctly, but the change is not allowed. -/
  | rejected
  | unreadable
  deriving DecidableEq

def Certificate.read (text : String) : Option Certificate :=
  match Json.parse text >>= fromJson? with
  | .ok certificate => if certificate.text = text then some certificate else none
  | .error _ => none

def check (text : String) : Answer :=
  match Certificate.read text with
  | none => .unreadable
  | some certificate =>
    if certificate.Accepts certificate.original.translate then .accepted else .rejected

/-! ### The proof -/

theorem Certificate.text_of_read {text : String} {certificate : Certificate}
    (isRead : Certificate.read text = some certificate) : certificate.text = text := by
  unfold Certificate.read at isRead
  split at isRead
  · split at isRead
    · simp_all
    · contradiction
  · contradiction

/-- If the checker accepts a text, then the text describes a query with `DISTINCT` and the same
query without it, the rule allows that change, and both give the same answer for all rows the table
allows. -/
theorem sameAnswer_of_check {text : String} (accepted : check text = .accepted) :
    ∃ proven : TableQuery,
      proven.query.CanDropDistinct proven.schema ∧
      (Certificate.mk proven.sent proven.withoutDistinct.sent).text = text ∧
      ∀ rows, proven.schema.Allows rows →
        proven.query.SameAnswer proven.query.withoutDistinct proven.schema rows := by
  unfold check at accepted
  split at accepted
  · contradiction
  · next certificate isRead =>
    split at accepted
    · next accepts =>
      obtain ⟨sameOriginal, sameCandidate, allowed⟩ := accepts
      refine ⟨certificate.original.translate, allowed, ?_, fun _ => allowed.sameAnswer⟩
      rw [← sameOriginal, ← sameCandidate]
      exact Certificate.text_of_read isRead
    · contradiction

/-- The same promise written with plain lists instead of the definitions above. If one of them
changes so that an accepted text promises less, this stops building.

`outputColumns = outputColumns` looks empty, but it fails if the theorem stops covering them. -/
example (text : String) (accepted : check text = .accepted) :
    ∃ (name : SentTableName) (width : Nat) (columns : Vector Column width)
      (key returned : List (Fin width)) (filter : Option (ColumnEquals width)),
      let sent (repeats : Repeats) : SentQuery :=
        ⟨⟨name, columns.toList.map (·.name), key.map (·.val)⟩, repeats, returned.map (·.val),
          filter.map fun condition => ⟨condition.column.val, condition.value⟩⟩
      (toJson (Certificate.mk (sent .remove) (sent .keep))).compress = text ∧
      key ≠ [] ∧ (∀ position ∈ key, position ∈ returned) ∧
      ∀ rows : List (Vector Int width),
        (rows.Pairwise fun row other =>
          key.map (fun position => row[position]) ≠ key.map (fun position => other[position])) →
        let matching := rows.filter fun row =>
          filter.all fun condition => row[condition.column] == condition.value
        let output := matching.map fun row => returned.map fun position => row[position]
        let outputColumns := returned.map fun position => columns[position]
        output.eraseDups.Perm output ∧ outputColumns = outputColumns := by
  obtain ⟨⟨name, _, ⟨columns, key⟩, ⟨_, returned, filter⟩⟩, ⟨rfl, hasKey, returnsKey⟩, sameText,
    sameAnswer⟩ := sameAnswer_of_check accepted
  exact ⟨name, _, columns, key, returned, filter, sameText, hasKey, returnsKey, sameAnswer⟩

-- Fails the build if the proof starts to rely on anything beyond Lean's standard assumptions.
/--
info: 'VeriSQL.sameAnswer_of_check' depends on axioms: [propext, Classical.choice, Quot.sound]
-/
#guard_msgs in
#print axioms sameAnswer_of_check

end VeriSQL
