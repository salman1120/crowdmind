CREATE TABLE private.daily_run_counts (
    day date PRIMARY KEY,
    count bigint NOT NULL CHECK (count >= 0)
);
REVOKE ALL ON private.daily_run_counts FROM PUBLIC, anon, authenticated;

INSERT INTO private.daily_run_counts (day, count)
SELECT (created_at AT TIME ZONE 'UTC')::date, count(*)
FROM private.runs
WHERE created_at >= date_trunc('day', clock_timestamp(), 'UTC')
GROUP BY 1;

CREATE FUNCTION private.count_admitted_run() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = ''
AS $$
BEGIN
    INSERT INTO private.daily_run_counts (day, count)
    VALUES ((NEW.created_at AT TIME ZONE 'UTC')::date, 1)
    ON CONFLICT (day) DO UPDATE SET count = private.daily_run_counts.count + 1;
    RETURN NEW;
END;
$$;
REVOKE ALL ON FUNCTION private.count_admitted_run() FROM PUBLIC, anon, authenticated;
CREATE TRIGGER count_admitted_run AFTER INSERT ON private.runs
FOR EACH ROW EXECUTE FUNCTION private.count_admitted_run();
