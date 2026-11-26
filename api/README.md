
Questa è un API Spring Boot

per farla partire posizionarsi da terminale all'interno della cartella api/demo e lanciare comando:
./gradlew build
./gradlew bootRun

gli endpoint disponibili da testare sono su localhost:8080/swagger-ui.html

///

se si vuole modificare qualcosa in mig-t

andare in cartella tool, fare le modifiche, in seguito buildare con: mvn install
copiare il file 'mig-t-beta.jar'(che si trova in tool/target), in api/demo/src/main/java/com/migapi/demo/libs

