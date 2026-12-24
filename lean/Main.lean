import VeriSQL.Certificate

/-!
The checker program. It reads one certificate and prints one word. The exit status repeats the
answer. Lean exits with 1 when it crashes, so 1 is never an answer.
-/

def main : IO UInt32 := do
  match VeriSQL.check (← (← IO.getStdin).readToEnd) with
  | .accepted => answer "accepted" 0
  | .rejected => answer "rejected" 3
  | .unreadable => answer "unreadable" 4
where
  answer (word : String) (status : UInt32) : IO UInt32 := do
    let output ← IO.getStdout
    output.putStrLn word
    output.flush  -- a word that cannot be delivered is a crash, not an answer
    return status
