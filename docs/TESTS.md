# Tests

A test costs time each time it runs and each time someone reads it. A test that cannot catch a bug, or that fails without one, teaches people to ignore a red result. This document says which tests are worth writing in this project.

## What a test protects

A test is written only when the behaviour it protects can be named from the point of view of a caller. "A transfer larger than the balance is refused" is a behaviour, while "the function calls the helper twice" is an implementation detail.

A test is kept when it answers yes to the first four questions.

1. Does it protect a behaviour that the code promises?
2. Was it seen failing when that behaviour broke?
3. Does it keep passing after a refactor that changes nothing visible?
4. Does it give information that no other test gives?
5. Do its name and its message say what broke?
6. Is it fast and does it give the same result each time?

## How cases are chosen

The cases come from what the code promises, not from its branches.

* **Equivalence classes.** Inputs that the code treats in the same way form a class, and one example of each class is enough.
* **Boundaries.** For an ordered range the test uses the edge and the value beside it. For a range from 0.01 to 100.00 these are 0.00, 0.01, 100.00 and 100.01.
* **Decision tables.** When several conditions combine, one test covers each distinct outcome.
* **State transitions.** One test covers each transition that matters, such as a pending account that becomes active.
* **Known failures.** Empty values, very large or negative numbers, text where a number is expected and two requests at the same time.

## How a test is written

* It has three parts in order, which are the preparation, the action and the check.
* It checks one behaviour, and its name reads as a sentence, for example `refuses_an_amount_with_three_decimals`.
* It checks results and public state, never private fields or the order of internal calls.
* It has no condition, and its expected value is worked out by hand and not with the formula of the code. A loop appears only when a rule must hold for a whole range, such as every price from 0.01 to 1000.00.
* It prefers real objects. A double replaces only what is slow, random or outside the program, such as a clock, the network or an external service.
* It does not depend on the clock, on unseeded random values, on the order of the tests or on data left by another test.

## Kinds of test

* **Unit tests** check one piece of logic without the database or the network, in `backend/tests`.
* **Concurrency checks** use the running stack, because row locks, unique keys and deadlocks exist only in the real database. `scripts/concurrency_check.py` sends many requests at once and then checks that no balance is negative, that each balance equals its ledger and that the total money does not change.
* **Security tests** are added when a weakness is fixed. The request that used to work is sent again and the test shows that it is refused.

## What is not tested

* A check that cannot fail.
* A library or the framework itself.
* A constant or a getter with no rule behind it.
* Another example of a class that is already covered.
* Code run only to raise the coverage number.

## Seeing a test fail

A test counts only after it was seen failing. When a test or a fix is added, the code it protects is broken on purpose, for example by changing a comparison or removing a line, and the test must fail. Then the code is restored.

Coverage helps to find code that no test runs, but it is not a target, because a target pushes people to write tests that run code without checking it.

## Sources

[Software Engineering at Google](https://abseil.io/resources/swe-book/html/ch12.html), chapter 12 on unit testing, and Martin Fowler on [test coverage](https://martinfowler.com/bliki/TestCoverage.html).
