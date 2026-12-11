# Free-contribution savings plan

Each Revoloot account has one simulated savings pot. Users can inspect the pot and
recent transfers through `/savings`, and may deposit or withdraw an amount of their
choice. Each transfer requires explicit confirmation. No fixed contribution or target
is imposed; progress is the amount accumulated and its transfer history.

Opening `/savings` enables voluntary savings suggestions while proactivity is active.
At most one suggestion is delivered per calendar week. Penny may choose an amount
using the available balance and recent spending, and can remain silent. The user must
open `/savings` and confirm, change or cancel the suggestion; suggestions never move
money by themselves. Bank availability and sufficient funds are checked at execution.

Transfers are internal movements, not income or spending. Bank and local balances
can differ when bank synchronization is delayed. Automatic round-ups are future work.
