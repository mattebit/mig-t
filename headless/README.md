# MIG-T headless

## Quickstart

Inside this folder:

```bash
javac -cp libs/mig-t-beta-jar-with-dependencies.jar -d out src/main/java/demo/App.java
java -cp "out:libs/mig-t-beta-jar-with-dependencies.jar" migt.App testdata
```

## Notes

The **wrapper** `App.java` is in `src/main/java/demo` if jar re-building is needed next you should copy it in `/libs`. In Wrapper the method `buildEntityConfigurationMessage` simulate the HTTP calls in line 55 >> boolean passed = test.execute(capturedMessages, messageTypes); --> where text are exec.

In **testdata** you can found the `msg_def.json`, `openidferation`, and a `test` folder, which contains the json files to exec.
