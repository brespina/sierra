# Derive the review schedule from attempt history

We store only attempts and compute each problem's due date from them on read, instead of saving a due date or interval per problem. This lets us change the scheduling rule without migrating data and makes undo a single delete, at the cost of recomputing on every read, which is trivial at this size.
