# tickets-routing-31-12-26 - repair 1

## Errors found
1. **major** `.agent-system/agentctl.py`, `watch`: ticket chats are looked up only when the leader's state is `absent`. A leader that is `unknown` for
   two loops ends the connector although a ticket chat is live. Evidence: `.orchestrator/runs/tickets/logs/checks-T2-f3c6193314d7a67a/review-repro.log`
   (leader closed plus two other Claude chats in the folder; leader terminal without a readable status).
2. **minor** `_ticket_record`: the cwd is compared only for known states, because `_herdr_record` drops the record when the state is `unknown`. A
   same-name terminal of another workspace without a reported status gives `unknown` instead of `absent`; its notice is dropped after 10 minutes.
3. **minor** `_herdr_record_for_workspace`, recorded-terminal step: if the recorded terminal is a ticket chat whose state is `unknown`, the record is
   None and the ticket's terminal is returned as the leader's target.

## Proposed fix
1. In `watch`, look tickets up whenever the leader's state is `absent` or `unknown` (still never in the normal loop with a live leader). A live
   ticket chat resets `gone_count`.
2. In `_ticket_record`, read the record straight from `S.Hc(runner=runner).agent_record(name)` with the same exception handling as `_herdr_record`, keep the
   record even when the state is `unknown`, and return `absent` when it has a cwd that isn't this workspace. No record at all and `unknown` stays `unknown`.
   Don't change `_herdr_record` itself.
3. In the recorded-terminal step, skip the terminal when it equals the saved `terminal` of one of this workspace's tickets AND either no record came
   back or the record's name is a ticket name. A record with another name is the leader (terminal ids can be reused after a restart).
4. Tests for each: leader unknown + ticket live stays, and ends after the ticket closes; other-workspace same name with null status -> leader gets the
   closed-chat notice; recorded terminal belonging to an unknown ticket chat is not used as the leader.

## Boundaries
- Same as the original task file's Boundaries, except: none.

## Do not
- Rewrite earlier work or touch files not listed in Proposed fix.

## Run these
- `env -u AGENT_KIT_TICKET python3 -m pytest -q -p no:cacheprovider .agent-system/tests`: expect all pass
- `.agent-system/scripts/verify.sh --quick`: expect exit 0

## Deliver
- Same branch, keep earlier changes. Overwrite the report JSON at the same path;
  `commits` lists ALL task commits since base_sha (or [] if commits are blocked).
