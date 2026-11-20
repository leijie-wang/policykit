Historical proposal records
===========================

The proposal execution API has been retired. Current workflows use PolicyRun;
explicit governed operations use ActionRequest. The dashboard shows those two
concepts, with no pending/completed proposal sections.

``policyengine.history.models`` maps old Proposal, DataStore and ballot tables
for migration and archive inspection. These models reject writes and have no
execution or vote-counting helpers. They are unavailable through script context.
Existing rows and foreign-key links are preserved; no archived procedure resumes.
