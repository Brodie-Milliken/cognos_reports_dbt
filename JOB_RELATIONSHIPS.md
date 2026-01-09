# How Jobs Relate to the Things They Run

## Overview

Jobs in Cognos are tracked in the audit tables and can run various types of objects (reports, report views, other jobs, agents, etc.). The relationship is established through job steps.

## Key Tables

### 1. COGIPF_RUNJOB
Contains job execution records. Each record represents a job that was run.

**Key Columns:**
- `COGIPF_JOBPATH` - Path to the job definition (e.g., `/content/folder[@name='Jobs']/jobDefinition[@name='My Job']`)
- `COGIPF_SESSIONID` - Session identifier (links to job steps)
- `COGIPF_REQUESTID` - Request identifier (links to job steps)
- `COGIPF_STEPID` - Step identifier
- `COGIPF_STATUS` - Execution status (Success, Failure, etc.)
- `COGIPF_RUNTIME` - Execution time in milliseconds

### 2. COGIPF_RUNJOBSTEP
Contains job step execution records. Each record represents a step within a job that runs something.

**Key Columns:**
- `COGIPF_JOBSTEPPATH` - Path to what the step runs (reports, reportViews, other jobs, agents, etc.)
- `COGIPF_TARGET_TYPE` - Type of object being run (typically "JobStepDefinition")
- `COGIPF_SESSIONID` - Session identifier (links to parent job)
- `COGIPF_REQUESTID` - Request identifier (links to parent job)
- `COGIPF_STEPID` - Step identifier
- `COGIPF_SUBREQUESTID` - Sub-request identifier
- `COGIPF_STATUS` - Execution status
- `COGIPF_RUNTIME` - Execution time in milliseconds

## Relationship Structure

```
COGIPF_RUNJOB (Job Execution)
    │
    ├─ COGIPF_SESSIONID ────┐
    ├─ COGIPF_REQUESTID ────┼───> Links to
    └─ COGIPF_STEPID         │
                            │
COGIPF_RUNJOBSTEP (Job Step Execution)
    │
    ├─ COGIPF_SESSIONID ────┘
    ├─ COGIPF_REQUESTID ────┘
    ├─ COGIPF_STEPID
    └─ COGIPF_JOBSTEPPATH ────> Points to what runs:
                                    - Reports: report[@name='...']
                                    - Report Views: reportView[@name='...']
                                    - Other Jobs: jobDefinition[@name='...']
                                    - Agents: agentDefinition[@name='...']
```

## Join Keys

Jobs are linked to their steps using:
- **COGIPF_SESSIONID** - Identifies the user session
- **COGIPF_REQUESTID** - Identifies the specific request/execution

### SQL Join Example

```sql
SELECT 
    j.COGIPF_JOBPATH AS job_path,
    s.COGIPF_JOBSTEPPATH AS step_path,
    s.COGIPF_TARGET_TYPE AS step_type,
    s.COGIPF_STATUS AS step_status
FROM COGIPF_RUNJOB j
INNER JOIN COGIPF_RUNJOBSTEP s 
    ON j.COGIPF_SESSIONID = s.COGIPF_SESSIONID 
    AND j.COGIPF_REQUESTID = s.COGIPF_REQUESTID
WHERE j.COGIPF_JOBPATH IS NOT NULL
    AND s.COGIPF_JOBSTEPPATH IS NOT NULL
```

## What Job Steps Can Run

Based on the `COGIPF_JOBSTEPPATH` column, job steps can execute:

1. **Reports** - Direct report execution
   - Pattern: `/content/.../report[@name='Report Name']`
   - Example: `/content/folder[@name='Jobs']/report[@name='Daily Sales Report']`

2. **Report Views** - Report view execution
   - Pattern: `/content/.../reportView[@name='Report View Name']`
   - Example: `/content/package[@name='Sales']/reportView[@name='Daily Sales by Region']`

3. **Other Jobs** - Nested job execution
   - Pattern: `/content/.../jobDefinition[@name='Job Name']`
   - Example: `/content/folder[@name='Trigger Jobs']/jobDefinition[@name='Daily Sales Job']`

4. **Agents** - Agent execution
   - Pattern: `/content/.../agentDefinition[@name='Agent Name']`
   - Example: `/content/folder[@name='Jobs']/agentDefinition[@name='Data Refresh Agent']`

## Example Relationships

### Example 1: Job Running Report Views
```
Job: "Daily Sales - New England Job"
  └─ Step 1: Runs reportView "Daily Sales by Region"
  └─ Step 2: Runs reportView "Daily-Weekly Sales KPIs - North Zone"
  └─ Step 3: Runs reportView "Daily-Weekly Sales KPIs - South Zone"
```

### Example 2: Job Running Other Jobs
```
Job: "Retail Sales - Daily - Northwest"
  └─ Step 1: Runs job "Retail Sales - Daily - Mid Atlantic"
  └─ Step 2: Runs job "Retail Sales - Daily - Southeast"
  └─ Step 3: Runs job "Retail Sales - Daily - Florida"
```

### Example 3: Job Running Reports Directly
```
Job: "Daily Short Job Reports"
  └─ Step 1: Runs report "USAA Call Center Admin Daily"
  └─ Step 2: Runs report "Farmers Daily Billing Extract Report"
```

## Additional Data Sources

### Admin Console Data
The `data/admin_console/run_jobs_*.csv` files contain job execution data from the Cognos Admin Console, which includes:
- Job/Report name
- Path
- Run by (user)
- Requested time

This data can be combined with audit data for a complete picture of job executions.

### COGIPF_RUNREPORT
The `COGIPF_RUNREPORT` table tracks direct report executions (not through jobs). It can be linked to jobs via:
- `COGIPF_SESSIONID` - Links to user sessions
- `COGIPF_REPORTPATH` - Path to the report that was run

## Notes

- A single job execution can have multiple steps
- Steps can run different types of objects (reports, reportViews, jobs, agents)
- The relationship is established at execution time through session and request IDs
- Job steps are always of type "JobStepDefinition" in the `COGIPF_TARGET_TYPE` column
- The actual object type is determined by parsing the `COGIPF_JOBSTEPPATH` column






