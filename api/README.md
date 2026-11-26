# API Spring Boot

description

## Quickstart

While in folder `api/demo`:

```bash
./gradlew build
./gradlew bootRun
```

For any modification (e.g., msg_def, tests in `src/main/resources/testdata`) run again both command.

The endpoints will be available to test at `localhost:8080/swagger-ui.html`

## Notes

If some modification are needed on mig-t, the tool is available in `/tool`. To apply them build it with:

```bash
 mvn install
```

Copy the file `mig-t-beta.jar` from `tool/target` to `api/demo/src/main/java/com/migapi/demo/libs`
