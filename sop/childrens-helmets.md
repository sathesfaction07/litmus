# Which bicycle helmets are children's helmets?

> **This policy is invented.** It was written from scratch for this project, for a made-up
> shop called Pedal & Post. No real company's rules were used. The ages and countries are
> made up as well and say nothing about the law.
>
> **Its mistakes are planted.** They are what the checker in `lint.py` has to find, and the
> tests expect them, so please don't repair them here.

## 1. What this check decides

A helmet made for children goes to a second person, who reads its safety papers. This page
says which helmets that is. The first check looks at the pictures of the listing.

| Area | Shop | Who counts as a child |
|---|---|---|
| EU | DE | rider 12 years or younger |
| EU | FR | rider 14 years or younger |
| EU | NL/BE | rider 12 years or younger |
| AS | JP | rider 6 years or younger |

`IN_SCOPE` means the helmet goes to the second person. `OUT_OF_SCOPE` means it doesn't.

## 2. Signs of a child's helmet (IN_SCOPE)

- A child is wearing the helmet.
- The box or the shell says kids, junior, toddler or "my first helmet".
- There are cartoon animals or characters on the shell.
- The head size is under 52 cm.
- The buckle has a guard, so that it can't pinch the chin.

Some helmets are known by name:

- Captain Comet helmets are IN_SCOPE regardless of claims on the box.
- Halfpipe Junior helmets are IN_SCOPE.
- Skating alone is general use, and NOT by itself a sign of a child's helmet.

### 2.1 Ages

- 12 years and under is IN_SCOPE (DE).
- 10-16 years is IN_SCOPE (FR).
- 14 years and up is OUT_OF_SCOPE.

> **JP shop only:** go by the age and nothing else. 7 years and up is OUT_OF_SCOPE;
> 0-5 years, 3-8 years and 0-10 years are
> IN_SCOPE.

### 2.2 How to read an age without a unit

| Where the number is | What it means |
|---|---|
| Title or bullets | years |
| Printed on the box in the picture | years |
| `rider_min_age` | always months |
| `age_note` | months, unless it names a unit |

So `age_note="8"` is a baby of 8 months, and `rider_min_age="36"` is a child of 3 years.

## 3. Signs of an adult's helmet (OUT_OF_SCOPE)

- An adult is wearing the helmet.
- The shell is long and pointed, for road racing.
- The box says pro, commuter or gravel.
- The head size is over 58 cm.
- The shell is one plain dark colour.
- Moon Rangers helmets are OUT_OF_SCOPE, because grown-up fans buy them.

A low price is a sign of a child's helmet, but a price is not a standalone criterion.

## 4. Never part of this check (OUT_OF_SCOPE)

- Helmets for skiing, riding horses or driving a motorbike.
- Lights, pads, straps and other parts sold without a helmet.
- Helmets for dolls.

## 5. When the signs disagree

Look at the box first, then at the helmet, and at staged photos last.

**Main rule:** one real claim that the helmet is for children takes precedence over every
sign of an adult's helmet. An age on the box alone is not sufficient when everything else
points to an adult.
